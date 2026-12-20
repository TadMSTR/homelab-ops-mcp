// This file is forge's deployment of the server, so its paths are absolute, not derived from
// __dirname: forge recreates the process from a copy of this file in a scratch directory, where
// __dirname is that directory. The script is the release forge-deploy builds,
// /opt/venvs/system-ops/current -> releases/<sha> (a fresh venv per commit from uv.lock, with the
// telemetry extra), not this checkout; its .venv is the dev environment. Logs go to ~/logs.
// Adjust the paths and LOG_FILE for another host.
const os = require("os");
const path = require("path");

const LOG_FILE = path.join(os.homedir(), "logs", "system-ops.log");

module.exports = {
  apps: [
    {
      name: "system-ops",
      // The console script the package installs, run directly. There is no wrapper: PM2
      // fork_mode has no ulimit option, and since 0.5.2 main() sets RLIMIT_CORE to 0, soft
      // and hard, before anything else (HLOPS-1 audit LOW: no core dumps on crash), which
      // replaced run-hardened.sh's `ulimit -c 0`. Changing script, cwd or args needs
      // `pm2 delete` + `pm2 start`: `pm2 restart` reuses the config PM2 already holds.
      script: "/opt/venvs/system-ops/current/bin/homelab-ops-mcp",
      args: ["--host", "127.0.0.1", "--port", "8282"],
      cwd: "/opt/venvs/system-ops",
      interpreter: "none",

      // Declared explicitly, and deliberately minimal.
      //
      // Every variable the server reads has a safe in-code default, so only the
      // ones set differently here are declared. The full list is in the README:
      // LOG_LEVEL, LOG_FILE, SYSTEM_OPS_CHILD_ENV_ENFORCE,
      // SYSTEM_OPS_CHILD_ENV_ALLOWLIST, SYSTEM_OPS_OUTPUT_LIMIT_BYTES,
      // SYSTEM_OPS_ALLOWED_HOSTS and the telemetry endpoints. Host and port are
      // passed as `args` above, not through the environment. With the default
      // loopback bind, SYSTEM_OPS_ALLOWED_HOSTS stays unset: loopback Host names
      // are accepted on any port without it.
      //
      // SYSTEM_OPS_CHILD_ENV_ENFORCE is pinned to "false" rather than left
      // unset even though false is the in-code default. `pm2 restart
      // --update-env` can change a variable but cannot delete one, so a
      // variable that is present from the start can be flipped back; one that
      // was never declared can only be removed by `pm2 delete` + `pm2 start`
      // from a shell that does not have it set. Declaring it now is what makes
      // the rollback a one-line edit later.
      //
      // A process started by hand from an interactive shell carries far more
      // environment than this block declares, because PM2 freezes the whole
      // shell environment into its dump. That is not configuration, and
      // reproducing it here would be harmful: it would put whatever that shell
      // had sourced into a process that does not read it, and PM2 would write
      // it straight back out at the next `pm2 save`.
      //
      // Note this does not scrub inheritance: PM2 always passes the parent
      // environment through, so a `pm2 start` from an interactive shell still
      // inherits whatever that shell sourced. What this block asserts is what
      // the app *requires*.
      env: {
        SYSTEM_OPS_CHILD_ENV_ENFORCE: "false",
        // Set explicitly rather than relying on PM2 capturing stderr. With it
        // set, the server writes its own JSON stream to this file and stderr
        // carries nothing, so there is one writer and one format.
        //
        // Deliberately the same path as out_file/error_file below: one file means
        // one logrotate rule (use copytruncate), and a second path would need a
        // second logrotate claim. The handle is opened
        // in append mode, which is what makes copytruncate safe — writes resume
        // at the new end of file rather than leaving a sparse gap.
        //
        // Do NOT add pm2-logrotate. It is not installed, and a second mechanism
        // would double-claim these files, which logrotate treats as a hard
        // error that fails the whole daily run.
        LOG_FILE,

        // Telemetry. Only OTLP is enabled; the InfluxDB and NATS sinks stay
        // unset, so telemetry.py never starts its background loop thread.
        //
        // 127.0.0.1:4317 is the conventional OTLP gRPC port of a collector on
        // the same host. Point it at yours, or delete the line to turn OTLP off.
        //
        // If you also set INFLUXDB_URL, use an address this host process can
        // resolve: a container-network name that works inside Docker will not.
        OTEL_EXPORTER_OTLP_ENDPOINT: "http://127.0.0.1:4317",
        // The PM2 app name, so the service is findable in your tracing backend
        // under the name an operator already uses for it. The package default
        // is "homelab-ops-mcp".
        OTEL_SERVICE_NAME: "system-ops",
      },

      restart_delay: 5000,
      max_restarts: 10,
      min_uptime: "10s",

      out_file: LOG_FILE,
      error_file: LOG_FILE,
      merge_logs: true,
      time: true,
    },
  ],
};
