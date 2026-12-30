// Reproducible test-only shim, only for our original old synthetic source probe.
const cp = require("node:child_process"), path = require("node:path");
const spawn = cp.spawn;
cp.spawn = function(command, args, options) {
  const env = options?.env;
  if (/^uv(?:\.exe)?$/i.test(command) && env?.SW_SOURCE_TEST_TRACE && env.SW_TEST_NETWORK_GUARD === "1") {
    const testRoot = process.env.SW_UI_WORKDIR;
    if (!testRoot || path.resolve(options.cwd) !== path.join(path.resolve(testRoot),"backend")) {
      throw Error("Unexpected source-test working directory");
    }
    options = { ...options, env: { ...env, PYTHONPATH: [__dirname, env.PYTHONPATH].join(path.delimiter) } };
  }
  return spawn.call(this, command, args, options);
};
