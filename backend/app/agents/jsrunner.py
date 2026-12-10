"""Jest/Vitest configs and sandbox commands. Everything is written into the sandbox copy only."""

import base64
import shlex

from app.models.stack import ModuleProfile
from app.services.sandbox import SandboxCommand

TESTS_DIR = "__uml_tests__"
RESULTS_FILE = ".uml-results.json"
JEST_CONFIG_NAME = ".uml-jest.config.cjs"
VITEST_CONFIG_NAME = ".uml-vitest.config.mjs"
GLOBAL_MODULES = "/usr/local/lib/node_modules"
MAX_TEST_BYTES = 60_000  # keeps the base64 payload under the 128 KB single-argument limit

_JEST = r"""module.exports = {
  rootDir: __dirname,
  testMatch: ['<rootDir>/__uml_tests__/**/*.test.[jt]s?(x)'],
  testEnvironment: __ENV__,
  transform: {
    '^.+\\.[jt]sx?$': ['/usr/local/lib/node_modules/ts-jest', {
      diagnostics: false,
      tsconfig: { allowJs: true, jsx: 'react-jsx', esModuleInterop: true, module: 'commonjs', target: 'es2020',
                  skipLibCheck: true, isolatedModules: true, resolveJsonModule: true },
    }],
  },
  transformIgnorePatterns: ['/node_modules/'],
  clearMocks: true,
  testTimeout: 15000,
};
"""
_VITEST = """export default {
  esbuild: { jsx: 'automatic' },
  test: {
    include: ['__uml_tests__/**/*.test.{js,jsx,ts,tsx}'],
    environment: __ENV__,
    clearMocks: true,
    testTimeout: 15000,
  },
};
"""


def pick_framework(module: ModuleProfile) -> str:
    deps = set(module.dependencies)
    if "vitest" in deps:
        return "vitest"
    if deps & {"jest", "ts-jest", "babel-jest"}:
        return "jest"
    return "vitest" if "vite" in deps else "jest"


def jest_config(environment: str) -> str:
    env = "'node'" if environment == "node" else f"'{GLOBAL_MODULES}/jest-environment-jsdom'"
    return _JEST.replace("__ENV__", env)


def vitest_config(environment: str) -> str:
    return _VITEST.replace("__ENV__", "'node'" if environment == "node" else "'jsdom'")


def write_file_command(module_path: str, rel_path: str, content: str, name: str) -> SandboxCommand:
    b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
    q = shlex.quote(rel_path)
    script = f'mkdir -p "$(dirname {q})" && printf %s \'{b64}\' | base64 -d > {q}'
    return SandboxCommand(command=("sh", "-c", script), workdir=module_path, name=name)


def run_command(module_path: str, framework: str, name: str = "run") -> SandboxCommand:
    if framework == "vitest":
        cmd = f"vitest run --config {VITEST_CONFIG_NAME} --reporter=json --outputFile={RESULTS_FILE}"
    else:
        cmd = f"jest --config {JEST_CONFIG_NAME} --ci --json --outputFile={RESULTS_FILE} --forceExit"
    script = (
        f"rm -f {RESULTS_FILE}; {cmd} >/tmp/uml-run.out 2>&1; "
        f"if [ -s {RESULTS_FILE} ]; then echo '<<UML_RESULTS>>'; cat {RESULTS_FILE}; "
        "else echo '<<UML_RUNNER_OUTPUT>>'; tail -c 4000 /tmp/uml-run.out; fi; exit 0"
    )
    return SandboxCommand(command=("sh", "-c", script), workdir=module_path, name=name)