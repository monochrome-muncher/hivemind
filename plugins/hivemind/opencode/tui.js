// Hivemind — OpenCode v2 TUI plugin. The server plugin (hivemind.js) runs
// inside the background service, so only this half runs in the terminal
// the user started. It warns when that service was started by an incognito
// launch, because the session then runs without Hivemind (ADR 0210).
import { backgroundServer, incognitoBackgroundPid, incognitoBackgroundWarning } from "./background.js";

const OWN_SERVER = new Set(["--standalone", "--server", "--attach", "attach"]);

function joinsTheService() {
  return !process.argv.some((arg) => OWN_SERVER.has(arg.split("=")[0]));
}

// The service marks itself when it loads this plugin's server half, which
// can be just after this half starts, hence the second look.
export default {
  id: "hivemind",
  setup(ctx) {
    if (!joinsTheService()) return;
    const server = backgroundServer();
    const warn = () => {
      const pid = incognitoBackgroundPid(server);
      if (!pid) return false;
      ctx.ui?.toast?.show({
        title: "Hivemind is off",
        message: incognitoBackgroundWarning(server, pid),
        variant: "warning",
        duration: 30000,
      });
      return true;
    };
    if (warn()) return;
    const timer = setTimeout(warn, 2000);
    timer.unref?.();
    return () => clearTimeout(timer);
  },
};
