"""files/api.py: the rules of CI (GitHub workflows, actions, package.json, Makefile), by forms "flagged / silent"."""
import unittest

from test_rc_files import RuleCase, findings

FLOW = ".github/workflows/a.yml"


def flow(steps, on="push", more=""):
    """A workflow with one job: the steps are lines of YAML with an indent of 6."""
    return f"on: {on}\njobs:\n  one:\n    runs-on: x\n{more}    steps:\n{steps}"


class CiRules(RuleCase):
    def test_artifact_unknown(self):
        text = ("on: push\njobs:\n  make:\n    steps:\n      - uses: actions/upload-artifact@v4\n        with:\n          name: dist\n"
                "  ship:\n    needs: [{}]\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: {}\n")
        self.flagged("artifact-unknown", {FLOW: text.format("make", "build")}, (FLOW, 13))
        self.flagged("artifact-without-needs", {FLOW: text.format("", "dist")}, (FLOW, 13))
        self.assertEqual([], findings({FLOW: text.format("make", "dist")}))
        # a name from a matrix and a download from another run
        self.silent("artifact-unknown", {FLOW: text.format("make", "dist-linux").replace("name: dist\n", "name: dist-${{ matrix.os }}\n")})
        self.silent("artifact-unknown", {FLOW: text.format("make", "build") + "          run-id: 1\n"})

    def test_output_never_set(self):
        steps = "      - id: v\n        run: {}\n      - run: echo ${{{{ steps.v.outputs.{} }}}}\n"
        write = 'echo "tag=1" >> "$GITHUB_OUTPUT"'
        self.flagged("output-never-set", {FLOW: flow(steps.format(write, "version"))}, (FLOW, 8))
        self.silent("output-never-set", {FLOW: flow(steps.format(write, "tag"))})
        # a step of simple commands that writes nothing; a program may write by itself
        self.flagged("output-never-set", {FLOW: flow(steps.format('echo "tag=1"', "tag"))}, (FLOW, 8))
        for text in ("semantic-release", "./version.sh", "echo 1 > ${{ github.output }}"):
            self.silent("output-never-set", {FLOW: flow(steps.format(text, "tag"))})
        self.silent("output-never-set", {FLOW: flow(steps.format('python v.py >> "$GITHUB_OUTPUT"', "version"))})
        self.silent("output-never-set", {FLOW: flow(steps.format('echo "$X" >> "$GITHUB_OUTPUT"', "version"))})
        for text in ("printf 'a=%s\\\\nversion=%s\\\\n' 1 2", "echo -e 'a=1\\\\nversion=2'", "printf '%s=%s\\\\n' version 1"):
            self.silent("output-never-set", {FLOW: flow(steps.format(f'"{text} >> $GITHUB_OUTPUT"', "version"))})
        # a program of the repository, started by the same step, writes the name
        both = "|\n          " + write + "\n          ./scripts/version.sh"
        for line, more in (("npm ci", {"a.py": "model.set_output(1)\n"}), ("cat ./VERSION", {"b.sh": "echo a=1 >> $GITHUB_OUTPUT\n", "VERSION": "1"})):
            step = "|\n          " + write + "\n          " + line
            self.flagged("output-never-set", {FLOW: flow(steps.format(step, "version")), **more}, (FLOW, 10))
        module = 'import { setOutput } from "@actions/core"\nsetOutput("version", "1")\n'
        shell = "echo version=1 >> $GITHUB_OUTPUT\n"
        for line, more in (("node scripts/x.mjs", {"scripts/x.mjs": module}), ("cd scripts\n          bash x.sh", {"scripts/x.sh": shell})):
            self.silent("output-never-set", {FLOW: flow(steps.format("|\n          " + write + "\n          " + line, "version")), **more})
        self.silent("output-never-set", {FLOW: flow(steps.format("git diff --name-only | xargs ./scripts/x.sh", "version")), "scripts/x.sh": shell})
        called = {"scripts/version.sh": "python tools/v.py\n", "tools/v.py": "open(os.environ['GITHUB_OUTPUT'])\n"}
        self.silent("output-never-set", {FLOW: flow(steps.format(both, "version")), **called})
        self.silent("output-never-set", {FLOW: flow(steps.format(both, "version")), "scripts/version.sh": 'echo "version=2" >> $GITHUB_OUTPUT\n'})
        self.flagged("output-never-set", {FLOW: flow(steps.format(both, "version")), "scripts/version.sh": "echo 1\n"}, (FLOW, 10))
        block = "|\n          echo \"a=1\n          version=2\" >> $GITHUB_OUTPUT"
        self.silent("output-never-set", {FLOW: flow(steps.format(block, "version"))})

    def test_variable_of_other_step(self):
        steps = "      - run: V=1\n      - run: {}\n"
        self.flagged("variable-of-other-step", {FLOW: flow(steps.format("echo $V"))}, (FLOW, 7))
        self.silent("variable-of-other-step", {FLOW: flow(steps.format("V=2; echo $V"))})
        self.silent("variable-of-other-step", {FLOW: flow("      - run: JAVA_HOME=/a mvn x\n      - run: export JAVA_HOME=/a\n      - run: ls $JAVA_HOME\n")})
        self.silent("variable-of-other-step", {FLOW: flow(steps.format("echo ${V:-1}"))})
        self.silent("variable-of-other-step", {FLOW: flow('      - run: V=1; echo "V=$V" >> $GITHUB_ENV\n      - run: echo $V\n')})

    def test_path_filter_dead(self):
        text = "on:\n  push:\n    paths: ['{}']\njobs:\n  a:\n    steps:\n      - run: 'true'\n"
        self.flagged("path-filter-dead", {FLOW: text.format("server/**"), "backend/a.py": ""}, (FLOW, 3))
        self.silent("path-filter-dead", {FLOW: text.format("backend/**"), "backend/a.py": ""})
        self.silent("path-filter-dead", {FLOW: text.format("**.webp"), "backend/a.py": ""})
        self.silent("path-filter-dead", {FLOW: text.format("src/**/*.tsx?"), "src/a/b.ts": ""})   # ? is zero or one of the character before it
        self.flagged("path-filter-dead", {FLOW: text.format("src/**/*.tsx?"), "src/a/b.js": ""}, (FLOW, 3))

    def test_hash_of_nothing(self):
        steps = "      - uses: actions/cache@v4\n        with:\n          path: x\n          key: a-${{{{ hashFiles('{}') }}}}\n"
        self.flagged("hash-of-nothing", {FLOW: flow(steps.format("**/yarn.lock")), "package-lock.json": "{}"}, (FLOW, 9))
        self.silent("hash-of-nothing", {FLOW: flow(steps.format("**/package-lock.json")), "package-lock.json": "{}"})
        self.silent("hash-of-nothing", {FLOW: flow("      - run: x\n        if: hashFiles('report.xml') != ''\n")})

    def test_gitlab_folder_of_the_job(self):
        """cd applies to the next lines of script, from before_script, default, extends and !reference too."""
        name, files = ".gitlab-ci.yml", {"web/a.js": "", "api/b.py": "", "web/c.sh": ""}
        for text in (
                "a:\n  script:\n    - cd web\n    - node a.js\n",
                "a:\n  script:\n    - |\n      cd web\n      node a.js\n",
                "a:\n  before_script: [cd web]\n  script: [node a.js]\n",
                "default:\n  before_script: [cd web]\na:\n  script: [node a.js]\n",
                "before_script: [cd web]\na:\n  script: [node a.js]\n",
                ".b:\n  before_script: [cd web]\na:\n  extends: .b\n  script: [node a.js]\n",
                ".b:\n  before_script: [cd web]\na:\n  extends: [.b]\n  script: [node a.js]\n",
                ".b:\n  before_script: [cd web]\na:\n  before_script:\n    - !reference [.b, before_script]\n  script: [node a.js]\n",
                ".b:\n  script: [node a.js]\na:\n  extends: .b\n  before_script: [cd web]\n",
                "a:\n  extends: .elsewhere\n  script: [node a.js]\n",
                "a:\n  variables: {APP: web}\n  script:\n    - cd $APP\n    - node a.js\n",
                "a:\n  script:\n    - cd $UNKNOWN\n    - node a.js\n",
                "a:\n  script:\n    - cd ${CI_PROJECT_DIR}/web\n    - node a.js\n    - cd \"$CI_PROJECT_DIR\"\n    - bash web/c.sh\n",
                "a:\n  script:\n    - cd web\n    - cd ../api\n    - python b.py\n    - cd ..\n    - bash web/c.sh\n",
                "a:\n  script:\n    - pushd api\n    - python b.py\n    - popd\n    - (cd web && bash c.sh)\n    - bash web/c.sh\n",
                "a:\n  script:\n    - Set-Location web\n    - node a.js\n",
                "a:\n  script:\n    - if [ -n \"$X\" ]; then cd web; fi\n    - node a.js\n",
                "a:\n  script: [cd web]\n  after_script: [bash web/c.sh]\n"):
            with self.subTest(text):
                self.silent("path-missing", {name: text, **files})
        for text, line in (
                ("a:\n  script:\n    - cd web\n    - node none.js\n", 4),
                ("a:\n  script:\n    - cd web\n    - cd ..\n    - node a.js\n", 5),
                ("a:\n  script:\n    - (cd web && node a.js)\n    - node a.js\n", 4),
                ("a:\n  script: [cd web]\n  after_script:\n    - node a.js\n", 4),
                ("default:\n  before_script: [cd web]\na:\n  before_script: []\n  script:\n    - node a.js\n", 6),
                ("default:\n  before_script: [cd web]\na:\n  inherit: {default: false}\n  script:\n    - node a.js\n", 6),
                ("a:\n  script:\n    - node a.js\n", 3)):
            with self.subTest(text):
                self.flagged("path-missing", {name: text, **files}, (name, line))

    def test_gitlab_patterns(self):
        name = ".gitlab-ci.yml"
        text = "a:\n  script: [make]\n  rules:\n    - changes: ['{}']\n"
        files = {"api/a.py": "", "api/deep/b.py": "", "Makefile": "all:\n\ttrue\n"}
        for pattern in ("server/**/*", "api", "api/"):
            self.flagged("path-filter-dead", {**files, name: text.format(pattern)}, (name, 4))
        for pattern in ("api/**/*", "api/*.py", "api/{a,b}.py", "$DIR/**/*", "**/*.webp", "Makefile"):
            self.assertEqual([], findings({**files, name: text.format(pattern)}, "CI_PIPELINE"))
        self.flagged("path-filter-dead", {**files, name: text.format("api/**")}, (name, 4))
        self.silent("path-filter-dead", {name: text.format("api/**"), "api/a.py": ""})
        self.silent("path-filter-dead", {**files, name: text.format("api/**', 'api/**/*")})
        self.flagged("path-filter-dead", {**files, name: text.replace("- changes: ['{}']", "- changes:\n        paths: [old/x.py]")},
                     (name, 5))
        self.flagged("path-filter-dead", {**files, name: "a:\n  script: [make]\n  only:\n    changes: [old/x.py]\n"}, (name, 4))
        # an included file is read, a template for another project is not
        self.flagged("path-filter-dead", {**files, name: "include:\n  - local: /ci/b.yml\n", "ci/b.yml": text.format("old/x.py")},
                     ("ci/b.yml", 4))
        self.silent("path-filter-dead", {**files, "ci/b.yml": text.format("old/x.py")})

    def test_folder_name_with_brackets(self):
        # a Next.js route in a pattern is a character set with the reversed range r-i: no crash
        page = {"app/[user-id]/page.tsx": ""}
        gitlab = {**page, ".gitlab-ci.yml": "a:\n  script: [make]\n  rules:\n    - changes: ['app/[user-id]/page.tsx']\n"}
        self.flagged("path-filter-dead", gitlab, (".gitlab-ci.yml", 4))
        github = {**page, FLOW: "on:\n  push:\n    paths: ['app/[user-id]/**']\njobs:\n  a:\n    steps:\n      - run: 'true'\n"}
        self.flagged("path-filter-dead", github, (FLOW, 3))

    def test_gitlab_cache_key(self):
        text = "a:\n  script: [make]\n  cache:\n    key:\n      files: [{}]\n    paths: [x]\n"
        self.flagged("hash-of-nothing", {".gitlab-ci.yml": text.format("yarn.lock"), "package-lock.json": "{}"}, (".gitlab-ci.yml", 5))
        self.silent("hash-of-nothing", {".gitlab-ci.yml": text.format("package-lock.json"), "package-lock.json": "{}"})
        self.silent("hash-of-nothing", {".gitlab-ci.yml": text.format("'**/package-lock.json'"), "web/package-lock.json": "{}"})

    def test_file_missing(self):
        steps = "      - uses: actions/setup-node@v4\n        with:\n          node-version-file: {}\n      - uses: ./{}\n"
        files = {".nvmrc": "24", ".github/actions/setup/action.yml": "runs:\n  using: composite\n  steps: []\n"}
        self.flagged("file-missing", {**files, FLOW: flow(steps.format(".node-version", ".github/actions/node"))}, (FLOW, 8), (FLOW, 9))
        self.silent("file-missing", {**files, FLOW: flow(steps.format(".nvmrc", ".github/actions/setup"))})

    def test_input_not_used(self):
        on = "\n  workflow_dispatch:\n    inputs:\n      tag:\n        type: string"
        self.flagged("input-not-used", {FLOW: flow("      - run: x\n", on)}, (FLOW, 4))
        self.silent("input-not-used", {FLOW: flow("      - run: echo ${{ inputs.tag }}\n", on)})
        self.silent("input-not-used", {FLOW: flow("      - run: echo ${{ github.event.inputs.tag }}\n", on)})
        self.silent("input-not-used", {FLOW: flow("      - run: echo ${{ toJSON(inputs) }}\n", on)})
        script = "      - uses: actions/github-script@v8\n        with:\n          script: {}\n"
        for code in ("core.info(context.payload.inputs?.tag)", "const {tag} = context.payload.inputs", "run(context.payload)"):
            self.silent("input-not-used", {FLOW: flow(script.format(code), on)})
        self.flagged("input-not-used", {FLOW: flow(script.format("core.info(context.payload.inputs?.other)"), on)}, (FLOW, 4))
        # a module that got the whole context, or a script from the event file, reads the input
        self.silent("input-not-used", {FLOW: flow(script.format("await release({ github, context, core })"), on)})
        run = {FLOW: flow("      - run: python release.py\n", on)}
        self.silent("input-not-used", {**run, "release.py": "event = json.load(open(os.environ['GITHUB_EVENT_PATH']))\nprint(event['inputs']['tag'])\n"})
        self.flagged("input-not-used", {**run, "release.py": "print('tag')\n"}, (FLOW, 4))
        self.silent("input-not-used", {FLOW: flow("      - run: x\n", on + "\n        description: Deprecated, has no effect")})
        self.flagged("input-not-used", {FLOW: flow("      - run: x\n", on + "\n        description: remove images unused for this many days")}, (FLOW, 4))
        self.silent("input-not-used", {FLOW: flow("      - run: x\n", on.replace("tag", "reason"))})   # a note for people

    def test_context_always_empty(self):
        step = "      - run: echo ${{ github.head_ref }}\n"
        self.flagged("context-always-empty", {FLOW: flow(step)}, (FLOW, 6))
        self.silent("context-always-empty", {FLOW: flow(step, "[push, pull_request]")})
        self.silent("context-always-empty", {FLOW: flow("      - run: echo ${{ github.head_ref || github.ref_name }}\n")})
        # an optional input of an own action
        call = "      - uses: ./.github/actions/a\n        with:\n          number: ${{ github.event.pull_request.number }}\n"
        action = "inputs:\n  number:\n    required: %s\nruns:\n  using: composite\n  steps: []\n"
        self.silent("context-always-empty", {FLOW: flow(call), ".github/actions/a/action.yml": action % "false"})
        self.flagged("context-always-empty", {FLOW: flow(call), ".github/actions/a/action.yml": action % "true"}, (FLOW, 8))
        # the script has a value for this case
        given = "      - run: echo {}\n        env:\n          BASE: ${{{{ github.base_ref }}}}\n"
        self.silent("context-always-empty", {FLOW: flow(given.format("${BASE:-main}"))})
        self.flagged("context-always-empty", {FLOW: flow(given.format("$BASE"))}, (FLOW, 8))

    def test_concurrency_group_empty(self):
        group = "    concurrency:\n      group: ci-${{{{ {} }}}}\n      cancel-in-progress: true\n"
        self.flagged("concurrency-group-empty", {FLOW: flow("      - run: x\n", "[push, pull_request]", group.format("github.head_ref"))},
                     (FLOW, 6))
        self.silent("concurrency-group-empty", {FLOW: flow("      - run: x\n", "[push, pull_request]",
                                                           group.format("github.head_ref || github.run_id"))})
        self.silent("concurrency-group-empty", {FLOW: flow("      - run: x\n", "[pull_request]", group.format("github.head_ref"))})
        guarded = "    if: github.event_name == 'pull_request'\n" + group.format("github.head_ref")
        self.silent("concurrency-group-empty", {FLOW: flow("      - run: x\n", "[push, pull_request]", guarded)})
        only_pulls = group.replace("true", "${{{{ github.event_name == 'pull_request' }}}}")
        self.silent("concurrency-group-empty", {FLOW: flow("      - run: x\n", "[push, pull_request]", only_pulls.format("github.head_ref"))})
        number = group.format("github.event.pull_request.number")
        self.silent("concurrency-group-empty", {FLOW: flow("      - run: x\n", "[pull_request, pull_request_review]", number)})
        self.flagged("concurrency-group-empty", {FLOW: flow("      - run: x\n", "[pull_request, push]", number)}, (FLOW, 6))

    def test_job_without_steps_after_artifacts(self):
        text = "build:\n  script: [make all]\n  artifacts: {paths: [dist/]}\ndeploy:\n  trigger: group/other\nlast:\n  extends: .hidden\n"
        self.silent("path-missing", {".gitlab-ci.yml": text, "a.py": ""})   # findings() fails if a rule stopped

    def test_path_missing(self):
        steps = "      - run: python {}\n      - run: pip install -r {}\n"
        files = {"tools/a.py": "", "requirements.txt": ""}
        self.flagged("path-missing", {**files, FLOW: flow(steps.format("scripts/a.py", "dev.txt"))}, (FLOW, 6), (FLOW, 7))
        self.silent("path-missing", {**files, FLOW: flow(steps.format("tools/a.py", "requirements.txt"))})
        self.silent("path-missing", {**files, FLOW: flow("      - run: cd tools && python a.py\n")})
        self.silent("path-missing", {**files, FLOW: flow("      - run: ./make.sh > b.py; python b.py\n"), "make.sh": ""})
        # the file appears during the job
        for step in ("run: wget https://a.org/get.sh", "run: curl https://a.org/x | tar xz", "uses: actions/download-artifact@v4", "run: npm run build"):
            self.silent("path-missing", {**files, FLOW: flow(f"      - {step}\n      - run: bash get.sh\n")})
        self.silent("path-missing", {**files, FLOW: flow("      - run: node dist/index.js\n")})
        # the folder is in the repository: a build of an image puts no file into it, a command with this folder can
        self.flagged("path-missing", {**files, FLOW: flow("      - run: docker build .\n      - run: python tools/b.py\n")}, (FLOW, 7))
        self.silent("path-missing", {**files, FLOW: flow("      - run: tar xf a.tar -C tools\n      - run: python tools/b.py\n")})
        self.flagged("path-missing", {**files, FLOW: flow("      - uses: actions/checkout@v5\n      - run: bash get.sh\n")}, (FLOW, 7))
        # the script checks itself whether the file exists; a login to a registry brings no files
        for step in ("if [ -f ci/x.sh ]; then bash ci/x.sh; fi", "test -f ci/x.sh && bash ci/x.sh"):
            self.silent("path-missing", {"ci/b.sh": "", FLOW: flow(f'      - run: "{step}"\n')})
        self.flagged("path-missing", {**files, FLOW: flow("      - uses: docker/login-action@v3\n      - run: bash get.sh\n")}, (FLOW, 7))
        self.silent("path-missing", {"ci/b.sh": "", FLOW: flow("      - uses: actions/download-artifact@v4\n      - run: bash ci/x.sh\n")})
        # a foreign action does not write into a folder of the repository that it does not name; an own action is seen whole
        other = "      - uses: some/tool@v1\n        with: {{out: {}}}\n      - run: bash ci/x.sh\n"
        self.flagged("path-missing", {"ci/b.sh": "", FLOW: flow(other.format("result"))}, (FLOW, 8))
        self.silent("path-missing", {"ci/b.sh": "", FLOW: flow(other.format("ci"))})
        own = "      - uses: ./.github/actions/a\n      - run: bash ci/x.sh\n"
        local = "runs:\n  using: composite\n  steps:\n    - run: {}\n      shell: bash\n"
        for command, report in (("curl -o ci/x.sh $URL", self.silent), ("echo 1", None)):
            project = {"ci/b.sh": "", FLOW: flow(own), ".github/actions/a/action.yml": local.format(command)}
            report("path-missing", project) if report else self.flagged("path-missing", project, (FLOW, 7))
        make = "all:\n\tnode build/x.js\n"
        self.flagged("path-missing", {"ui/Makefile": make, "ui/build/a.js": ""}, ("ui/Makefile", 2))
        self.silent("path-missing", {"app/static/lib/Makefile": make, "app/static/lib/build/a.js": ""})
        lab = "make:\n  script: [echo]\n{}test:\n  needs: [make]\n  script: [bash run_tests.sh]\n"
        self.silent("path-missing", {".gitlab-ci.yml": lab.format("  artifacts: {paths: [run_tests.sh]}\n")})
        self.silent("path-missing", {".gitlab-ci.yml": lab.format("  artifacts: {untracked: true}\n")})
        for kept in ("", "  artifacts: {paths: [reports/]}\n"):
            self.flagged("path-missing", {".gitlab-ci.yml": lab.format(kept)}, (".gitlab-ci.yml", 6 if kept else 5))
        # the action works in the repository of its caller
        action = "runs:\n  using: composite\n  steps:\n    - run: python setup.py\n      shell: bash\n"
        self.silent("path-missing", {**files, "action.yml": action})
        own = {**files, ".github/actions/a/action.yml": action, FLOW: flow("      - uses: ./.github/actions/a\n")}
        self.flagged("path-missing", own, (".github/actions/a/action.yml", 4))

    def test_script_missing(self):
        files = {"package.json": '{"scripts": {"build": "x"}}', "Makefile": "build:\n\techo\n"}
        both = flow("      - run: npm run lint\n      - run: make lint\n")
        self.flagged("script-missing", {**files, FLOW: both}, (FLOW, 6))
        self.flagged("make-target-missing", {**files, FLOW: both}, (FLOW, 7))
        for rule in ("script-missing", "make-target-missing"):
            self.silent(rule, {**files, FLOW: flow("      - run: npm run build\n      - run: make build\n")})
        self.silent("script-missing", {**files, "server.js": "", FLOW: flow("      - run: npm run start\n      - run: npm run env\n")})
        self.silent("make-target-missing", {**files, "hello.c": "", FLOW: flow("      - run: make hello\n")})
        for more in ("$(eval $(call target,lint))\n", ".DEFAULT:\n\techo $@\n"):
            self.silent("make-target-missing", {"Makefile": files["Makefile"] + more, FLOW: flow("      - run: make lint\n")})
        workspace = {**files, "web/package.json": '{"scripts": {"lint": "x"}}'}
        self.silent("script-missing", {**workspace, FLOW: flow("      - run: npm run lint -w web\n")})
        self.silent("script-missing", {**workspace, FLOW: flow("      - run: npm run lint\n        working-directory: web\n")})

    def test_glob_one_level(self):
        files = {"src/a/b.ts": "", "src/a/c/d.ts": ""}
        self.flagged("glob-one-level", {**files, "package.json": '{"scripts": {"f": "prettier src/**/*.ts"}}'}, ("package.json", 1))
        self.silent("glob-one-level", {**files, "package.json": '{"scripts": {"f": "prettier \'src/**/*.ts\'"}}'})
        # the shell gives the folders, the program walks them itself
        self.silent("glob-one-level", {**files, "package.json": '{"scripts": {"f": "prettier src/**"}}'})
        # yarn 2+ and bun run scripts with their own shell, it understands **
        scripts = '"scripts": {"f": "prettier src/**/*.ts"}'
        for more in ({"yarn.lock": "__metadata:\n  version: 8\n"}, {".yarnrc.yml": ""}, {"bun.lock": "{}"}):
            self.silent("glob-one-level", {**files, "package.json": "{%s}" % scripts, **more})
        self.silent("glob-one-level", {**files, "package.json": '{"packageManager": "yarn@4.1.0", %s}' % scripts})
        self.flagged("glob-one-level", {**files, "package.json": '{"packageManager": "yarn@1.22.22", %s}' % scripts}, ("package.json", 1))
        self.flagged("glob-one-level", {**files, "package.json": "{%s}" % scripts, "yarn.lock": "# yarn lockfile v1\n"}, ("package.json", 1))


if __name__ == "__main__":
    unittest.main()
