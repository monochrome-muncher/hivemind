"""Hermetic checks on the deployment artifacts (DEP-1..DEP-15).

No cluster, no docker: parse every manifest, syntax-check every shell
fragment, and run the image entrypoint and the key-bootstrap Job script
against stubs. These catch the classes of bug that only ever surfaced on
the first real deploy (a heredoc terminator eaten by YAML indentation, a
masked CLI failure, a missing `generic`).
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest
import yaml

from hivemind.mcp.metrics import FAILURE_CODES

ROOT = Path(__file__).resolve().parents[2]
K8S = ROOT / "deploy" / "kubernetes"
WORKLOADS = [
    K8S / "hivemind-api-deployment.yaml",
    K8S / "hivemind-mcp-deployment.yaml",
    K8S / "admin" / "hivemind-admin-deployment.yaml",
    K8S / "portal" / "hivemind-portal-deployment.yaml",
    K8S / "bootstrap" / "keys-job.yaml",
    K8S / "maintenance" / "reextract-job.yaml",
]


def _load(path: Path) -> dict[str, Any]:
    doc = yaml.safe_load(path.read_text())
    assert isinstance(doc, dict)
    return doc


def _pod_spec(doc: dict[str, Any]) -> dict[str, Any]:
    return doc["spec"]["template"]["spec"]  # type: ignore[no-any-return]


def _shell_syntax_ok(shell: str, script: str) -> None:
    proc = subprocess.run([shell, "-n"], input=script, text=True, capture_output=True)
    assert proc.returncode == 0, f"{shell} -n failed:\n{proc.stderr}\n--- script ---\n{script}"


def test_every_manifest_parses() -> None:
    for path in [*sorted(K8S.rglob("*.yaml")), ROOT / "docker-compose.yaml"]:
        docs = list(yaml.safe_load_all(path.read_text()))
        assert docs, path


# --- DEP-1 / DEP-2: the CI scripts ------------------------------------------------


def _ci_scripts() -> dict[str, str]:
    ci = yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text())
    out: dict[str, str] = {}
    for name, job in ci.items():
        if not isinstance(job, dict):
            continue
        for key in ("before_script", "script", "after_script"):
            if key in job:
                out[f"{name}.{key}"] = "\n".join(job[key])
    return out


@pytest.mark.parametrize("name", sorted(_ci_scripts()))
def test_gitlab_ci_scripts_are_valid_shell(name: str) -> None:
    # DEP-1: the old inline heredoc lost its terminator to YAML indentation.
    _shell_syntax_ok("bash", _ci_scripts()[name])


def test_ci_helper_scripts_are_valid_posix_shell() -> None:
    for script in (ROOT / "scripts" / "ci-bootstrap-keys.sh", ROOT / "entrypoint.sh"):
        _shell_syntax_ok("sh", script.read_text())
        _shell_syntax_ok("dash", script.read_text())


def test_no_inline_heredoc_manifest_in_ci() -> None:
    assert "<<EOF" not in (ROOT / ".gitlab-ci.yml").read_text()


def test_create_secret_always_names_a_subtype() -> None:
    # DEP-2: `kubectl create secret <name>` is an error; it needs `generic`.
    for path in (
        ROOT / ".gitlab-ci.yml",
        ROOT / "scripts" / "ci-bootstrap-keys.sh",
        K8S / "secret-template.yaml",
        ROOT / "DEPLOY.md",
    ):
        for line in path.read_text().splitlines():
            m = re.search(r"create secret (\S+)", line)
            if m:
                assert m.group(1) in {"generic", "docker-registry", "tls"}, (path, line)


def test_no_bogus_kustomize_build_form() -> None:
    # DEP-11e: `kubectl kustomize build <dir>` passes a literal "build" arg.
    for path in [
        *ROOT.glob("*.md"),
        *(ROOT / "docs").rglob("*.md"),
        *K8S.rglob("*.yaml"),
        ROOT / ".gitlab-ci.yml",
    ]:
        assert "kubectl kustomize build" not in path.read_text(), path


def test_ci_images_are_pinned_and_deploy_is_serialised() -> None:
    text = (ROOT / ".gitlab-ci.yml").read_text()
    assert ":latest" not in text
    ci = yaml.safe_load(text)
    assert ci["deploy"]["resource_group"] == "production"
    assert '-p "$CI_REGISTRY_PASSWORD"' not in text
    assert "--password-stdin" in text


def test_deploy_runs_the_built_image_by_digest() -> None:
    # A tag can be pushed again by any pipeline of the project, merge requests included.
    ci = yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text())
    build, deploy = ci["build"], ci["deploy"]
    assert build["artifacts"]["reports"]["dotenv"] == "built-image.env"
    assert "BUILT_IMAGE=" in "\n".join(build["script"])
    assert deploy["dependencies"] == ["build"]
    deploy_script = "\n".join(deploy["script"])
    assert '"$K8S_IMAGE"@sha256:*) export IMAGE="$BUILT_IMAGE"' in deploy_script
    assert "CI_COMMIT_SHORT_SHA" not in deploy_script
    # The deploy job holds the cluster credentials.
    assert re.search(r"@sha256:[0-9a-f]{64}$", deploy["image"]["name"])


# --- DEP-9: the bootstrap Job and its script -------------------------------------


def _job_script() -> str:
    job = _load(K8S / "bootstrap" / "keys-job.yaml")
    container = _pod_spec(job)["containers"][0]
    assert container["command"][:2] == ["sh", "-c"]
    return str(container["command"][2])


def test_bootstrap_job_shape() -> None:
    job = _load(K8S / "bootstrap" / "keys-job.yaml")
    assert job["kind"] == "Job"
    assert job["spec"]["backoffLimit"] == 0  # a failure surfaces in CI, never silently retried
    assert "ttlSecondsAfterFinished" in job["spec"]
    container = _pod_spec(job)["containers"][0]
    refs = {(next(iter(e)), next(iter(e.values()))["name"]) for e in container["envFrom"]}
    assert ("secretRef", "hivemind-secrets") in refs
    assert ("configMapRef", "hivemind-config") in refs  # the embedding dim lives there


def test_bootstrap_job_runs_as_its_own_narrow_service_account() -> None:
    # ADR 0044: the Job is the only workload that mounts a token, and its
    # Role can create Secrets and get / delete hivemind-keys - nothing else.
    pod = _pod_spec(_load(K8S / "bootstrap" / "keys-job.yaml"))
    assert pod["serviceAccountName"] == "hivemind-keys-bootstrap"
    docs = {d["kind"]: d for d in yaml.safe_load_all((K8S / "bootstrap" / "rbac.yaml").read_text())}
    assert set(docs) == {"ServiceAccount", "Role", "RoleBinding"}
    assert docs["ServiceAccount"]["automountServiceAccountToken"] is False
    rules = docs["Role"]["rules"]
    assert all(r["apiGroups"] == [""] and r["resources"] == ["secrets"] for r in rules)
    granted = {(v, tuple(r.get("resourceNames", []))) for r in rules for v in r["verbs"]}
    assert granted == {
        ("create", ()),
        ("get", ("hivemind-keys",)),
        ("delete", ("hivemind-keys",)),
    }
    binding = docs["RoleBinding"]
    assert binding["roleRef"]["name"] == docs["Role"]["metadata"]["name"]
    assert binding["subjects"] == [
        {"kind": "ServiceAccount", "name": "hivemind-keys-bootstrap", "namespace": "hivemind"}
    ]


def test_bootstrap_job_script_is_valid_shell() -> None:
    _shell_syntax_ok("sh", _job_script())


def _stub_env(bindir: Path, **extra: str) -> dict[str, str]:
    """The environment for a script under test: ``bindir`` first on PATH, and
    none of the host's deploy variables (HIVEMIND_RUNNER, NAMESPACE, IMAGE,
    BOOTSTRAP_*) leaking into the run."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("HIVEMIND_", "BOOTSTRAP_", "FAKE_"))
        and k not in {"NAMESPACE", "IMAGE"}
    }
    return {**env, "PATH": f"{bindir}:{os.environ['PATH']}", **extra}


def _run_job_script(
    tmp_path: Path, keys_stub: str, **extra_env: str
) -> subprocess.CompletedProcess[str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in {"hivemind-migrate": "exit 0", "hivemind-keys": keys_stub}.items():
        stub = bindir / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755)
    return subprocess.run(
        ["sh", "-c", _job_script()],
        env=_stub_env(bindir),
        text=True,
        capture_output=True,
        timeout=30,
    )


def test_bootstrap_job_writes_the_secret_and_prints_no_key(tmp_path: Path) -> None:
    calls = tmp_path / "keys-calls"
    # Decoy key variables in the Job's environment: nothing may echo them.
    proc = _run_job_script(
        tmp_path,
        f'echo "$*" >> {calls}; echo "issued (not printed)"',
        ADMIN_KEY="decoy-admin-key",
        ORG_KEY="decoy-org-key",
    )
    assert proc.returncode == 0, proc.stderr
    assert calls.read_text().split() == [
        "--actor",
        "ci-bootstrap",
        "bootstrap-secret",
        "--secret",
        "hivemind-keys",
    ]
    # The old Job echoed ADMIN_KEY= / ORG_KEY= for the CI script to scrape.
    assert "KEY=" not in _job_script()
    output = proc.stdout + proc.stderr
    assert "KEY=" not in output and "decoy-" not in output


def test_bootstrap_job_fails_when_the_cli_fails(tmp_path: Path) -> None:
    proc = _run_job_script(tmp_path, "exit 1")
    assert proc.returncode != 0


def _bootstrap_with_fake_kubectl(
    tmp_path: Path, **extra_env: str
) -> subprocess.CompletedProcess[str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls = tmp_path / "calls"
    created = tmp_path / "created"
    applied = tmp_path / "applied"  # every manifest piped to `apply -f -`
    deleted = tmp_path / "deleted"  # every manifest piped to `delete -f -`
    kubectl = bindir / "kubectl"
    kubectl.write_text(
        textwrap.dedent(
            f"""\
            #!/bin/sh
            echo "$*" >> {calls}
            case "$*" in
              *"apply -f -"*) cat >> {applied}; echo "---" >> {applied}; exit 0 ;;
              *"delete --ignore-not-found=true -f -"*) cat >> {deleted}; exit 0 ;;
              *"get secret hivemind-keys"*)
                [ -n "$FAKE_API_ERROR" ] && {{ echo "Unable to connect to the server" >&2; exit 1; }}
                [ -n "$FAKE_SECRET_EXISTS" ] && echo secret/hivemind-keys
                [ -f {created} ] && echo secret/hivemind-keys
                exit 0 ;;
              *"get job"*succeeded*)
                [ -n "$FAKE_JOB_FAILS" ] && exit 0
                [ -z "$FAKE_NO_SECRET" ] && touch {created}
                echo 1 ;;
              *"get job"*failed*) [ -n "$FAKE_JOB_FAILS" ] && echo 1 ;;
              *" logs "*) echo "Kubernetes API create secret failed: HTTP 403" ;;
            esac
            exit 0
            """
        )
    )
    kubectl.chmod(0o755)
    return subprocess.run(
        ["sh", str(ROOT / "scripts" / "ci-bootstrap-keys.sh")],
        cwd=ROOT,
        env=_stub_env(bindir, IMAGE="reg/hivemind:abc", **extra_env),
        text=True,
        capture_output=True,
        timeout=60,
    )


def test_ci_bootstrap_runs_the_job_and_removes_its_rbac(tmp_path: Path) -> None:
    proc = _bootstrap_with_fake_kubectl(tmp_path)
    assert proc.returncode == 0, proc.stderr
    calls = (tmp_path / "calls").read_text().splitlines()
    applies = [i for i, c in enumerate(calls) if c.endswith("apply -f -")]
    deletes = [i for i, c in enumerate(calls) if "delete --ignore-not-found=true -f -" in c]
    assert len(applies) == 2  # the RBAC, then the Job
    assert deletes and deletes[-1] > applies[-1]  # RBAC removed after the Job
    # The script never reads keys and never creates the Secret itself.
    assert not any(" logs " in c or "create secret" in c for c in calls)
    assert "hivemind-keys secret created" in proc.stdout


def test_ci_bootstrap_applies_the_manifests_for_its_namespace_and_image(tmp_path: Path) -> None:
    proc = _bootstrap_with_fake_kubectl(tmp_path, NAMESPACE="ci-ns")
    assert proc.returncode == 0, proc.stderr
    calls = (tmp_path / "calls").read_text().splitlines()
    assert all(c.startswith("-n ci-ns ") for c in calls)
    applied = (tmp_path / "applied").read_text()
    # The RBAC binds the service account in the namespace the script was given...
    assert "namespace: ci-ns" in applied and "namespace: hivemind" not in applied
    # ...and the Job runs the image it was given, not the manifest's placeholder.
    assert "image: reg/hivemind:abc" in applied and "hivemind:0.0.0" not in applied
    # The RBAC is removed with the same namespace rewrite.
    deleted = (tmp_path / "deleted").read_text()
    assert "namespace: ci-ns" in deleted and "namespace: hivemind" not in deleted


def test_ci_bootstrap_shows_the_log_and_removes_rbac_when_the_job_fails(tmp_path: Path) -> None:
    proc = _bootstrap_with_fake_kubectl(tmp_path, FAKE_JOB_FAILS="1")
    assert proc.returncode != 0
    assert "HTTP 403" in proc.stderr  # the log holds no key (ADR 0044), so it is shown
    calls = (tmp_path / "calls").read_text()
    assert "delete --ignore-not-found=true -f -" in calls


def test_ci_bootstrap_fails_when_the_job_left_no_secret(tmp_path: Path) -> None:
    proc = _bootstrap_with_fake_kubectl(tmp_path, FAKE_NO_SECRET="1")
    assert proc.returncode != 0
    assert "missing" in proc.stderr


def test_ci_bootstrap_aborts_on_an_api_error_instead_of_assuming_absent(tmp_path: Path) -> None:
    proc = _bootstrap_with_fake_kubectl(tmp_path, FAKE_API_ERROR="1")
    assert proc.returncode != 0
    calls = (tmp_path / "calls").read_text()
    assert "apply" not in calls
    assert "delete job" not in calls


def test_ci_bootstrap_skips_when_the_secret_exists(tmp_path: Path) -> None:
    proc = _bootstrap_with_fake_kubectl(tmp_path, FAKE_SECRET_EXISTS="1")
    assert proc.returncode == 0
    assert "apply" not in (tmp_path / "calls").read_text()


def test_ci_bootstrap_rewrites_the_rolebinding_namespace() -> None:
    rbac = (K8S / "bootstrap" / "rbac.yaml").read_text()
    script = (ROOT / "scripts" / "ci-bootstrap-keys.sh").read_text()
    # The script's sed must hit exactly the RoleBinding subject's namespace line.
    assert rbac.count("namespace: hivemind\n") == 1
    assert "s|namespace: hivemind\\$|namespace: $NS|" in script


# --- DEP-4 / DEP-5 / DEP-12: workload hardening ------------------------------------


@pytest.mark.parametrize("path", WORKLOADS, ids=lambda p: p.name)
def test_workloads_are_hardened(path: Path) -> None:
    pod = _pod_spec(_load(path))
    # The bootstrap Job alone mounts its own narrow token (ADR 0044).
    assert pod["automountServiceAccountToken"] is (path.name == "keys-job.yaml")
    psc = pod["securityContext"]
    assert psc["runAsNonRoot"] is True
    assert isinstance(psc["runAsUser"], int) and psc["runAsUser"] > 0
    assert psc["seccompProfile"] == {"type": "RuntimeDefault"}
    for c in pod["containers"]:
        sc = c["securityContext"]
        assert sc["allowPrivilegeEscalation"] is False
        assert sc["readOnlyRootFilesystem"] is True
        assert sc["capabilities"] == {"drop": ["ALL"]}
        mounts = {m["mountPath"] for m in c.get("volumeMounts", [])}
        assert "/tmp" in mounts  # the only writable path


@pytest.mark.parametrize("path", WORKLOADS[:4], ids=lambda p: p.name)
def test_deployments_declare_resources(path: Path) -> None:
    res = _pod_spec(_load(path))["containers"][0]["resources"]
    assert res["requests"]["cpu"] and res["requests"]["memory"]
    assert res["limits"]["memory"]


@pytest.mark.parametrize("path", [*WORKLOADS[:2], WORKLOADS[3]], ids=lambda p: p.name)
def test_two_replica_deployments_spread_across_nodes(path: Path) -> None:
    pod = _pod_spec(_load(path))
    (tsc,) = pod["topologySpreadConstraints"]
    assert tsc["topologyKey"] == "kubernetes.io/hostname"
    assert tsc["whenUnsatisfiable"] == "ScheduleAnyway"  # preferred, never blocks a rollout


def test_optional_tree_has_network_policies_and_body_limit() -> None:
    # The policies are their own opt-in tree, NOT bundled with the Ingress.
    assert "networkpolicy.yaml" not in _load(K8S / "optional" / "kustomization.yaml")["resources"]
    kust = _load(K8S / "optional" / "networkpolicy" / "kustomization.yaml")
    assert kust["resources"] == ["networkpolicy.yaml"]
    docs = list(
        yaml.safe_load_all((K8S / "optional" / "networkpolicy" / "networkpolicy.yaml").read_text())
    )
    assert docs and all(d["kind"] == "NetworkPolicy" for d in docs)
    ingress = next(
        d
        for d in yaml.safe_load_all((K8S / "optional" / "ingress.yaml").read_text())
        if d["kind"] == "Ingress"
    )
    assert "nginx.ingress.kubernetes.io/proxy-body-size" in ingress["metadata"]["annotations"]


def _optional_ingresses() -> dict[str, dict[str, Any]]:
    docs = yaml.safe_load_all((K8S / "optional" / "ingress.yaml").read_text())
    return {d["metadata"]["name"]: d for d in docs if d["kind"] == "Ingress"}


def test_public_ingress_is_rate_limited() -> None:
    notes = _optional_ingresses()["hivemind"]["metadata"]["annotations"]
    for key in ("limit-rps", "limit-burst-multiplier", "limit-connections"):
        assert int(notes[f"nginx.ingress.kubernetes.io/{key}"]) > 0


def test_admin_api_is_denied_on_the_public_ingress_by_default() -> None:
    ingresses = _optional_ingresses()
    admin = ingresses["hivemind-admin-api"]
    notes = admin["metadata"]["annotations"]
    # Both spellings, so a controller that knows only one cannot fail open.
    for spelling in ("allowlist", "whitelist"):
        assert notes[f"nginx.ingress.kubernetes.io/{spelling}-source-range"] == "127.0.0.1/32"
    (rule,) = admin["spec"]["rules"]
    paths = rule["http"]["paths"]
    # The admin prefix, and the unauthenticated Prometheus target (ADR 0050).
    assert {(p["path"], p["pathType"]) for p in paths} == {
        ("/v1/admin", "Prefix"),
        # The agent portal's routes: its proxy calls the API in-cluster (ADR 0095).
        ("/v1/portal", "Prefix"),
        ("/metrics", "Exact"),
        # Admin-gated, but outside the /v1/admin prefix.
        ("/v1/metrics", "Exact"),
    }
    assert {p["backend"]["service"]["name"] for p in paths} == {"hivemind-api"}
    # Same host, so nginx prefers these paths over the public Ingress's /.
    assert rule["host"] == ingresses["hivemind"]["spec"]["rules"][0]["host"]
    assert admin["spec"]["tls"] == ingresses["hivemind"]["spec"]["tls"]


def test_egress_policy_is_its_own_opt_in_tree_and_fails_closed() -> None:
    netpol = K8S / "optional" / "networkpolicy"
    assert _load(netpol / "kustomization.yaml")["resources"] == ["networkpolicy.yaml"]
    assert _load(netpol / "egress" / "kustomization.yaml")["resources"] == ["egress.yaml"]
    (policy,) = yaml.safe_load_all((netpol / "egress" / "egress.yaml").read_text())
    assert policy["spec"]["policyTypes"] == ["Egress"]
    selected = {
        tuple(e["values"])
        for e in policy["spec"]["podSelector"]["matchExpressions"]
        if e["key"] == "app.kubernetes.io/component"
    }
    assert selected == {("api", "mcp", "admin", "portal", "reextract")}
    ports = {p["port"] for rule in policy["spec"]["egress"] for p in rule["ports"]}
    assert {53, 5432, 443, 8000} <= ports
    # Placeholder addresses come from the documentation range: unedited, the
    # policy reaches nothing outside the cluster (fails closed, not open).
    cidrs = [
        peer["ipBlock"]["cidr"]
        for rule in policy["spec"]["egress"]
        for peer in rule["to"]
        if "ipBlock" in peer
    ]
    assert cidrs and all(c.startswith("192.0.2.") for c in cidrs)


def test_runner_typo_is_gone() -> None:
    assert "HIVMIND" not in (K8S / "hivemind-api-deployment.yaml").read_text()


# --- DEP-3 / DEP-4 / DEP-7: the image, compose, the workflow -------------------------


def test_dockerfile_installs_from_the_lock_and_drops_root() -> None:
    text = (ROOT / "Dockerfile").read_text()
    assert "uv sync --locked" in text and "--no-dev" in text
    assert "--frozen" not in text  # --frozen would not notice pyproject/lock drift
    assert not re.search(r"pip install[^\n]*\s\.\s*$", text, re.M)  # the floating `pip install .`
    user = re.findall(r"^USER\s+(\S+)", text, re.M)
    assert user
    uid = user[-1].split(":")[0]
    assert uid.isdigit()
    assert uid != "0"
    assert "HIVEMIND_RUNNER" in text


def test_compose_publishes_dev_services_on_loopback_only() -> None:
    # mcp-http is the deliberate exception: remote agents must reach it.
    compose = yaml.safe_load((ROOT / "docker-compose.yaml").read_text())
    for svc in ("postgres", "vllm", "api", "admin", "portal"):
        for port in compose["services"][svc]["ports"]:
            assert str(port).startswith("127.0.0.1:"), (svc, port)


def test_github_workflow_hardening() -> None:
    text = (ROOT / ".github" / "workflows" / "docker-publish.yml").read_text()
    assert re.search(r"actions/checkout@[0-9a-f]{40}", text)
    wf = yaml.safe_load(text)
    # Write scopes (packages / id-token) never reach a pull_request run.
    assert "id-token" not in (wf.get("permissions") or {})
    assert "packages" not in (wf.get("permissions") or {})
    for name, job in wf["jobs"].items():
        perms = job.get("permissions") or {}
        if perms.get("packages") == "write" or perms.get("id-token") == "write":
            assert "github.event_name != 'pull_request'" in job.get("if", ""), name


def test_image_push_is_retried_once_and_signed_from_either_attempt() -> None:
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "docker-publish.yml").read_text())
    steps = {step.get("id"): step for step in wf["jobs"]["publish"]["steps"] if "id" in step}
    first, retry = steps["build-and-push"], steps["build-and-push-retry"]
    assert first["continue-on-error"] is True
    assert retry["if"] == "steps.build-and-push.outcome == 'failure'"
    assert retry["uses"] == first["uses"]
    assert retry["with"] == first["with"]
    sign = next(s for s in wf["jobs"]["publish"]["steps"] if "cosign sign" in s.get("run", ""))
    assert "build-and-push.outputs.digest" in sign["env"]["DIGEST"]
    assert "build-and-push-retry.outputs.digest" in sign["env"]["DIGEST"]


def test_mcp_registry_publish_runs_on_release_tags_after_the_image() -> None:
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "docker-publish.yml").read_text())
    job = wf["jobs"]["mcp-registry"]
    assert job["needs"] == "publish"  # the registry checks the pushed image's label
    assert "startsWith(github.ref, 'refs/tags/v')" in job["if"]
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert re.fullmatch(r"v\d+\.\d+\.\d+", job["env"]["MCP_PUBLISHER_VERSION"])
    steps = "\n".join(step.get("run", "") for step in job["steps"])
    assert "cosign verify-blob" in steps
    assert "login github-oidc" in steps
    assert "secrets." not in str(job)


# --- DEP-14: the entrypoint ----------------------------------------------------------


def _entrypoint_env(tmp_path: Path, migrate_body: str, runner_body: str) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in {"hivemind-migrate": migrate_body, "hivemind-mcp-http": runner_body}.items():
        stub = bindir / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755)
    return _stub_env(bindir)


def _started_stub(tmp_path: Path) -> tuple[str, Path]:
    """A migrate stub body that touches a marker once it runs, then sleeps."""
    marker = tmp_path / "migrate-started"
    return f'touch "{marker}"; exec sleep 60', marker


def _wait_until_started(marker: Path) -> None:
    deadline = time.monotonic() + 5.0
    while not marker.exists():
        assert time.monotonic() < deadline, "the migrate stub never started"
        time.sleep(0.01)


def test_entrypoint_migrates_then_execs_the_runner(tmp_path: Path) -> None:
    env = _entrypoint_env(tmp_path, "echo migrated", 'echo "runner $*"')
    proc = subprocess.run(
        ["sh", str(ROOT / "entrypoint.sh"), "--flag"], env=env, text=True, capture_output=True
    )
    assert proc.returncode == 0
    assert proc.stdout.split() == ["migrated", "runner", "--flag"]


def test_entrypoint_aborts_when_migration_fails(tmp_path: Path) -> None:
    env = _entrypoint_env(tmp_path, "exit 3", "echo SHOULD-NOT-RUN")
    proc = subprocess.run(
        ["sh", str(ROOT / "entrypoint.sh")], env=env, text=True, capture_output=True
    )
    assert proc.returncode == 3
    assert "SHOULD-NOT-RUN" not in proc.stdout


def test_entrypoint_sigterm_during_migration_exits_promptly(tmp_path: Path) -> None:
    body, started = _started_stub(tmp_path)
    env = _entrypoint_env(tmp_path, body, "echo SHOULD-NOT-RUN")
    proc = subprocess.Popen(
        ["sh", str(ROOT / "entrypoint.sh")], env=env, text=True, stdout=subprocess.PIPE
    )
    _wait_until_started(started)
    proc.send_signal(signal.SIGTERM)
    try:
        rc = proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert rc == 143
    assert proc.stdout is not None
    assert "SHOULD-NOT-RUN" not in proc.stdout.read()


def test_entrypoint_migrate_runner_passes_args_and_status(tmp_path: Path) -> None:
    env = _entrypoint_env(tmp_path, 'echo "migrate $*"; exit 4', "echo SHOULD-NOT-RUN")
    env["HIVEMIND_RUNNER"] = "migrate"
    proc = subprocess.run(
        ["sh", str(ROOT / "entrypoint.sh"), "--rollback", "1"],
        env=env,
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 4
    assert proc.stdout.split() == ["migrate", "--rollback", "1"]


def test_entrypoint_migrate_runner_sigterm_exits_promptly(tmp_path: Path) -> None:
    body, started = _started_stub(tmp_path)
    env = _entrypoint_env(tmp_path, body, "echo SHOULD-NOT-RUN")
    env["HIVEMIND_RUNNER"] = "migrate"
    proc = subprocess.Popen(["sh", str(ROOT / "entrypoint.sh")], env=env, text=True)
    _wait_until_started(started)
    proc.send_signal(signal.SIGTERM)
    try:
        assert proc.wait(timeout=10) == 143
    finally:
        if proc.poll() is None:
            proc.kill()


def test_api_pods_are_annotated_for_prometheus() -> None:
    """ADR 0050: Prometheus finds the /metrics target by pod annotations."""
    deployment = _load(K8S / "hivemind-api-deployment.yaml")
    notes = deployment["spec"]["template"]["metadata"]["annotations"]
    assert notes["prometheus.io/scrape"] == "true"
    assert notes["prometheus.io/path"] == "/metrics"
    port = deployment["spec"]["template"]["spec"]["containers"][0]["ports"][0]["containerPort"]
    assert notes["prometheus.io/port"] == str(port)


def test_mcp_pods_are_annotated_for_prometheus() -> None:
    """ADR 0104: the MCP runner serves /metrics on its app port."""
    deployment = _load(K8S / "hivemind-mcp-deployment.yaml")
    notes = deployment["spec"]["template"]["metadata"]["annotations"]
    assert notes["prometheus.io/scrape"] == "true"
    assert notes["prometheus.io/path"] == "/metrics"
    port = deployment["spec"]["template"]["spec"]["containers"][0]["ports"][0]["containerPort"]
    assert notes["prometheus.io/port"] == str(port)


def test_mcp_network_policy_admits_the_monitoring_namespace() -> None:
    path = K8S / "optional" / "networkpolicy" / "networkpolicy.yaml"
    policy = next(
        d for d in yaml.safe_load_all(path.read_text()) if d["metadata"]["name"] == "hivemind-mcp"
    )
    sources = [
        s["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"]
        for rule in policy["spec"]["ingress"]
        for s in rule["from"]
        if "namespaceSelector" in s
    ]
    assert "monitoring" in sources
    assert all(p["port"] == 8088 for rule in policy["spec"]["ingress"] for p in rule["ports"])


# --- the agent portal (ADR 0095) -----------------------------------------------------


@pytest.mark.parametrize("runner", ["admin", "portal"])
def test_entrypoint_skips_the_migration_for_the_web_apps(tmp_path: Path, runner: str) -> None:
    env = _entrypoint_env(tmp_path, "echo SHOULD-NOT-MIGRATE; exit 9", "")
    stub = tmp_path / "bin" / f"hivemind-{runner}"
    stub.write_text('#!/bin/sh\necho "served $*"\n')
    stub.chmod(0o755)
    env["HIVEMIND_RUNNER"] = runner
    proc = subprocess.run(
        ["sh", str(ROOT / "entrypoint.sh"), "--x"], env=env, text=True, capture_output=True
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == ["served", "--x"]


def test_portal_deploys_on_its_own_with_two_replicas_a_pdb_and_no_secret() -> None:
    portal = K8S / "portal"
    assert _load(portal / "kustomization.yaml")["resources"] == [
        "hivemind-portal-deployment.yaml",
        "hivemind-portal-service.yaml",
        "hivemind-portal-pdb.yaml",
    ]
    deployment = _load(portal / "hivemind-portal-deployment.yaml")
    assert deployment["spec"]["replicas"] == 2
    assert deployment["spec"]["strategy"]["rollingUpdate"]["maxUnavailable"] == 0
    labels = deployment["spec"]["selector"]["matchLabels"]
    assert labels == {"app.kubernetes.io/name": "hivemind", "app.kubernetes.io/component": "portal"}
    pdb = _load(portal / "hivemind-portal-pdb.yaml")
    assert pdb["spec"] == {"minAvailable": 1, "selector": {"matchLabels": labels}}
    assert _load(portal / "hivemind-portal-service.yaml")["spec"]["type"] == "ClusterIP"
    pod = _pod_spec(deployment)
    assert pod["enableServiceLinks"] is False
    (container,) = pod["containers"]
    assert "envFrom" not in container  # never the DSN or the embedder key
    env = {e["name"]: e.get("value") for e in container["env"]}
    assert env["HIVEMIND_RUNNER"] == "portal"
    assert env["HIVEMIND_PORTAL_API_URL"] == "http://hivemind-api:8000"
    assert not any("DATABASE" in name or "KEY" in name for name in env)
    for probe in ("livenessProbe", "readinessProbe"):
        assert container[probe]["httpGet"]["path"] == "/healthz"


def test_portal_ingress_example_is_internal_and_fails_closed() -> None:
    portal = K8S / "portal"
    (ingress,) = yaml.safe_load_all((portal / "ingress-internal.example.yaml").read_text())
    notes = ingress["metadata"]["annotations"]
    for spelling in ("allowlist", "whitelist"):
        assert notes[f"nginx.ingress.kubernetes.io/{spelling}-source-range"] == "127.0.0.1/32"
    assert (
        ingress["spec"]["ingressClassName"]
        != _optional_ingresses()["hivemind"]["spec"]["ingressClassName"]
    )
    assert ingress["spec"]["tls"]
    # An example to edit, applied by hand: no kustomization pulls it in.
    for kustomization in K8S.rglob("kustomization.yaml"):
        assert "ingress-internal.example.yaml" not in _load(kustomization).get("resources", [])
    # Nor does the public Ingress route anything to the portal.
    for public in _optional_ingresses().values():
        for rule in public["spec"]["rules"]:
            for path in rule["http"]["paths"]:
                assert path["backend"]["service"]["name"] != "hivemind-portal"


DEPLOYMENTS = {
    "api": K8S / "hivemind-api-deployment.yaml",
    "mcp": K8S / "hivemind-mcp-deployment.yaml",
    "admin": K8S / "admin" / "hivemind-admin-deployment.yaml",
    "portal": K8S / "portal" / "hivemind-portal-deployment.yaml",
}


def _pod_labels(component: str) -> dict[str, str]:
    return _load(DEPLOYMENTS[component])["spec"]["template"]["metadata"]["labels"]  # type: ignore[no-any-return]


def _container_ports(component: str) -> set[int]:
    return {
        p["containerPort"]
        for c in _pod_spec(_load(DEPLOYMENTS[component]))["containers"]
        for p in c.get("ports", [])
    }


def test_network_policies_select_the_pods_and_ports_the_deployments_declare() -> None:
    """A typo in a selector makes a policy select nothing and fail open, silently."""
    path = K8S / "optional" / "networkpolicy" / "networkpolicy.yaml"
    policies = {d["metadata"]["name"]: d for d in yaml.safe_load_all(path.read_text())}
    assert set(policies) == {f"hivemind-{c}" for c in DEPLOYMENTS}
    for component, labels in ((c, _pod_labels(c)) for c in DEPLOYMENTS):
        policy = policies[f"hivemind-{component}"]["spec"]
        assert policy["podSelector"]["matchLabels"].items() <= labels.items(), component
        assert policy["podSelector"]["matchLabels"]["app.kubernetes.io/component"] == component
        for rule in policy["ingress"]:
            assert {p["port"] for p in rule["ports"]} <= _container_ports(component), component
            for peer in rule["from"]:
                if "podSelector" in peer:
                    source = peer["podSelector"]["matchLabels"]
                    assert any(source.items() <= _pod_labels(c).items() for c in DEPLOYMENTS), peer


# (liveness, readiness) probe paths; every probe targets the container's own port.
PROBES = {
    "api": ("/v1/liveness", "/v1/health"),
    "mcp": ("/mcp/liveness", "/mcp/health"),
    "admin": ("/healthz", "/healthz"),
    "portal": ("/healthz", "/healthz"),
}


@pytest.mark.parametrize("component", PROBES)
def test_probes_hit_the_documented_paths_on_the_container_port(component: str) -> None:
    (container,) = _pod_spec(_load(DEPLOYMENTS[component]))["containers"]
    (port,) = _container_ports(component)
    liveness, readiness = PROBES[component]
    assert container["livenessProbe"]["httpGet"] == {"path": liveness, "port": port}
    assert container["readinessProbe"]["httpGet"] == {"path": readiness, "port": port}
    if "startupProbe" in container:
        assert container["startupProbe"]["httpGet"] == {"path": liveness, "port": port}


@pytest.mark.parametrize(
    ("component", "pdb"),
    [
        ("api", K8S / "hivemind-api-pdb.yaml"),
        ("mcp", K8S / "hivemind-mcp-pdb.yaml"),
        ("portal", K8S / "portal" / "hivemind-portal-pdb.yaml"),
    ],
)
def test_a_pdb_selects_its_deployments_pods(component: str, pdb: Path) -> None:
    deployment = _load(DEPLOYMENTS[component])
    selector = _load(pdb)["spec"]["selector"]["matchLabels"]
    assert selector.items() <= _pod_labels(component).items()
    assert selector == deployment["spec"]["selector"]["matchLabels"]


def test_portal_network_policy_admits_the_ingress_and_lets_it_reach_the_api() -> None:
    docs = yaml.safe_load_all(
        (K8S / "optional" / "networkpolicy" / "networkpolicy.yaml").read_text()
    )
    policies = {d["metadata"]["name"]: d for d in docs}
    assert policies["hivemind-portal"]["spec"]["ingress"][0]["ports"] == [{"port": 8080}]
    api_sources = [
        peer.get("podSelector", {}).get("matchLabels", {}).get("app.kubernetes.io/component")
        for rule in policies["hivemind-api"]["spec"]["ingress"]
        for peer in rule["from"]
    ]
    assert {"admin", "portal"} <= set(api_sources)


@pytest.mark.parametrize(
    ("compose_file", "port"),
    [("docker-compose.yaml", "8090"), ("docker-compose.standalone.yaml", "8190")],
)
def test_compose_runs_the_portal_on_loopback_without_a_database(
    compose_file: str, port: str
) -> None:
    service = yaml.safe_load((ROOT / compose_file).read_text())["services"]["portal"]
    env = service["environment"]
    assert env["HIVEMIND_RUNNER"] == "portal"
    assert env["HIVEMIND_PORTAL_API_URL"] == "http://api:8000"
    assert not any("DATABASE" in name for name in env)
    (published,) = service["ports"]
    assert published.startswith("127.0.0.1:") and port in published
    assert env["HIVEMIND_PORTAL_ALLOWED_HOSTS"] == "localhost:*,127.0.0.1:*"


def test_service_monitors_scrape_the_api_and_the_mcp_runner() -> None:
    # Its own opt-in tree (the Operator's CRDs may not exist).
    assert "monitoring" not in _load(K8S / "optional" / "kustomization.yaml")["resources"]
    assert _load(K8S / "optional" / "monitoring" / "kustomization.yaml")["resources"] == [
        "servicemonitor.yaml",
        "alerts.yaml",
    ]
    path = K8S / "optional" / "monitoring" / "servicemonitor.yaml"
    monitors = {d["metadata"]["name"]: d for d in yaml.safe_load_all(path.read_text())}
    assert set(monitors) == {"hivemind-api", "hivemind-mcp"}
    for name, monitor in monitors.items():
        assert monitor["kind"] == "ServiceMonitor"
        # A ServiceMonitor selects Services by their labels. Every Service
        # shares the name label: each monitor selects its own component too,
        # never the bare name (that would hit admin and portal).
        service = _load(K8S / f"{name}-service.yaml")
        selector = monitor["spec"]["selector"]["matchLabels"]
        labels = service["metadata"]["labels"]
        assert all(labels.get(k) == v for k, v in selector.items())
        assert selector == {k: labels[k] for k in selector}
        assert "app.kubernetes.io/component" in selector
        (endpoint,) = monitor["spec"]["endpoints"]
        assert endpoint["port"] in [p["name"] for p in service["spec"]["ports"]]
        assert endpoint["path"] == "/metrics"


def test_vital_signs_alerts_are_info_hints_on_series_the_api_serves() -> None:
    rule = _load(K8S / "optional" / "monitoring" / "alerts.yaml")
    assert rule["kind"] == "PrometheusRule" and rule["metadata"]["name"] == "hivemind-vital-signs"
    rules = {r["alert"]: r for group in rule["spec"]["groups"] for r in group["rules"]}
    assert set(rules) == {
        "HivemindFleetQuiet",
        "HivemindEchoRising",
        "HivemindRivalsLingering",
        "HivemindFloatingGapGrowing",
    }
    assert {r["labels"]["severity"] for r in rules.values()} == {"info"}
    assert all(r["annotations"]["description"] for r in rules.values())
    exposed = (ROOT / "src" / "hivemind" / "api" / "prometheus.py").read_text()
    for r in rules.values():
        for series in re.findall(r"hivemind_health_\w+", r["expr"]):
            assert series.removeprefix("hivemind_health_") in exposed, series


def test_vital_signs_alert_thresholds_match_the_admin_panel() -> None:
    rules = (K8S / "optional" / "monitoring" / "alerts.yaml").read_text()
    js = (ROOT / "src" / "hivemind" / "admin" / "static" / "vitals.js").read_text()
    assert "hivemind_health_echo_ratio) > 0.2" in rules and "echoRate: 0.2," in js
    assert "> 60 * 86400" in rules and "alternativeAgeDays: 60," in js


def test_grafana_dashboard_ships_with_the_monitoring_tree() -> None:
    kust = _load(K8S / "optional" / "monitoring" / "kustomization.yaml")
    (generator,) = kust["configMapGenerator"]
    assert generator["files"] == ["hivemind-dashboard.json"]
    assert generator["options"]["labels"]["grafana_dashboard"] == "1"
    dashboard = json.loads(
        (K8S / "optional" / "monitoring" / "hivemind-dashboard.json").read_text()
    )
    exprs = [t["expr"] for p in dashboard["panels"] for t in p.get("targets", [])]
    assert exprs
    # One installation at a time: the pool-wide gauges are read with max(), so
    # an "All" choice would show whichever namespace has the larger value. The
    # MCP runner may live in its own namespace, so it has its own choice.
    variables = {v["name"]: v for v in dashboard["templating"]["list"]}
    for name in ("namespace", "mcp_namespace"):
        variable = variables[name]
        assert variable["includeAll"] is False and variable["multi"] is False
        assert "allValue" not in variable
    assert "hivemind_usage_report_success" in variables["namespace"]["definition"]
    assert "hivemind_mcp_tool_calls_total" in variables["mcp_namespace"]["definition"]
    # Every query reads a Hivemind series in the chosen namespaces: MCP-only series in the MCP
    # namespace, series both runners serve in either.
    assert all("hivemind_" in e for e in exprs)
    for e in exprs:
        if "hivemind_mcp_" in e:
            assert 'namespace=~"$mcp_namespace"' in e
        elif "hivemind_http_" in e or "hivemind_search_degraded" in e:
            assert 'namespace=~"$namespace|$mcp_namespace"' in e
        else:
            assert 'namespace=~"$namespace"' in e
    # The tool panels split server failures from refusals by the same codes the runner names.
    failures = "|".join(sorted(FAILURE_CODES))
    tool_exprs = [e for e in exprs if 'outcome="error"' in e or "code=~" in e]
    assert tool_exprs and all(
        f'code=~"{failures}"' in e or f'code!~"{failures}"' in e for e in tool_exprs
    )
    # Unverified memories (ADR 0156) have a per-fleet panel, as on the admin Health page.
    assert any("hivemind_health_fleet_unverified" in e for e in exprs)
    # Writes per scope (ADR 0184 steering) are drawn as bars from the pool-wide count, one bar per
    # day or longer, counted against the previous bar and never below zero.
    by_scope = [p for p in dashboard["panels"] if "hivemind_entries_by_scope" in str(p)]
    assert sorted(p["fieldConfig"]["defaults"]["unit"] for p in by_scope) == [
        "percentunit",
        "short",
    ]
    for panel in by_scope:
        assert panel["fieldConfig"]["defaults"]["custom"]["drawStyle"] == "bars"
        assert panel["fieldConfig"]["defaults"]["custom"]["stacking"]["mode"] == "normal"
        assert panel["interval"] == "1d"
        (target,) = panel["targets"]
        assert target["expr"].startswith("clamp_min(max by (scope) (")
        assert "offset $__interval" in target["expr"]
        if panel["fieldConfig"]["defaults"]["unit"] == "percentunit":
            assert "group_left () (sum(clamp_min(" in target["expr"]
    # The pool-wide counters repeat on every api replica: never summed raw.
    for e in exprs:
        if "hivemind_searches" in e:
            assert "max by (fleet)" in e, e
