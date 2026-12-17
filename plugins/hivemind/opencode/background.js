// OpenCode v2's background service and KiloCode's daemon run every session
// that attaches to them with the environment of the launch that started
// them. One started by an incognito launch keeps Hivemind off for later
// normal sessions too, and nothing in those sessions says so. The plugin
// inside such a server leaves a marker holding the server's pid; a normal
// launch that finds the marker matching the live server warns (ADR 0210).
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";

function stateDir() {
  return process.env.XDG_STATE_HOME || join(homedir(), ".local", "state");
}

export function incognito() {
  const value = (process.env.HIVEMIND_INCOGNITO ?? "").trim().toLowerCase();
  return ["1", "true", "yes", "on"].includes(value);
}

// The long-lived server of the harness this process belongs to: its own
// record (where it writes its pid), our marker, and how to stop it.
export function backgroundServer() {
  const kilo = process.env.KILO === "1";
  const name = kilo ? "kilo" : "opencode";
  return {
    record: join(stateDir(), name, kilo ? "daemon.json" : "service.json"),
    marker: join(stateDir(), "hivemind", `${name}-incognito-server`),
    label: kilo ? "KiloCode daemon" : "OpenCode background service",
    stop: kilo ? "kilo daemon stop" : "opencode service stop",
  };
}

function positivePid(value) {
  const pid = Number(value);
  return Number.isInteger(pid) && pid > 0 ? pid : undefined;
}

function recordedPid(file) {
  try {
    return positivePid(JSON.parse(readFileSync(file, "utf8")).pid);
  } catch {
    return undefined;
  }
}

function markerPid(file) {
  try {
    return positivePid(readFileSync(file, "utf8").trim());
  } catch {
    return undefined;
  }
}

function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err?.code === "EPERM";
  }
}

// Inside the server process: true when this process is the recorded
// background server and it runs incognito. A recorded server sets the
// marker to match: its pid when incognito, none otherwise (so a pid reused
// after a reboot cannot match an old marker).
export function markIfIncognitoBackground(server) {
  if (recordedPid(server.record) !== process.pid) return false;
  const marked = incognito();
  try {
    if (!marked) {
      rmSync(server.marker, { force: true });
    } else {
      mkdirSync(dirname(server.marker), { recursive: true, mode: 0o700 });
      writeFileSync(server.marker, `${process.pid}\n`, { mode: 0o600 });
    }
  } catch {
    // The agent is still told; only the normal launch's warning is lost.
  }
  return marked;
}

// In a normal launch: the pid of the live background server when an
// incognito launch started it, else undefined. The marker names a pid, so a
// server restarted since (new pid) or a dead one never matches.
export function incognitoBackgroundPid(server) {
  if (incognito()) return undefined;
  const pid = recordedPid(server.record);
  if (!pid || pid === process.pid || markerPid(server.marker) !== pid || !alive(pid)) return undefined;
  return pid;
}

export function incognitoBackgroundWarning(server, pid) {
  return (
    `The ${server.label} (pid ${pid}) was started by an incognito session, so this session runs without Hivemind too. ` +
    `Run \`${server.stop}\` and start the session again to bring Hivemind back.`
  );
}

// For the agent, after the incognito text, in every session the incognito
// background server runs: the agent cannot tell a normal launch from an
// incognito one, so it tells the user either way.
export function incognitoBackgroundNote(server) {
  return ` This session runs in the ${server.label}, which an incognito session started, so every session it runs is incognito, also ones the user started normally: tell the user once that Hivemind stays off until they run \`${server.stop}\`.`;
}
