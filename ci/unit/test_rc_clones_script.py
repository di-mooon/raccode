"""clones/script.py: functions of JavaScript and TypeScript as trees of statements, to look for copies.

The tree-sitter packages are needed (the environment of raccode); without them nothing can be parsed, the tests are skipped."""
import importlib.util
import unittest

from load_modules import load

HAS_PARSER = all(importlib.util.find_spec(name) for name in (
    "tree_sitter", "tree_sitter_javascript", "tree_sitter_typescript"))
script = load("src/raccode/clones/script.py") if HAS_PARSER else None


def units(source, path="a.tsx"):
    return script.units_of(script.parse_script(path, source.encode("utf-8")), path)


def words(node):
    if node.kind in ("local", "global", "const"):
        return node.value + ("'" if node.kind == "local" else "")
    return "{}({})".format(node.kind + (":" + node.value if node.value else ""), ", ".join(map(words, node.kids)))


def lines(steps, depth=0):
    result = []
    for step in steps:
        head = step.kind + (":" + step.value if step.value else "")
        result.append(" " * depth + " ".join([head, *map(words, step.kids)]))
        for branch, inner in step.blocks:
            if inner:
                result.append(" " * depth + branch + ":")
                result.extend(lines(inner, depth + 1))
    return result


def body(source, path="a.tsx"):
    """The statements of the only function in the normal form."""
    return lines(units("function f(a: any, b: any, rows: any) {" + source + " " * 60 + "}", path)[0].steps)


def numbered(node, numbers):
    """The whole node: local names are replaced by numbers in their order, so the name of a variable does not matter and its place does."""
    if node.kind == "local":
        return numbers.setdefault(node.value, len(numbers))
    return (node.kind, node.value, *[numbered(kid, numbers) for kid in node.kids])


def shape(source, path="a.tsx"):
    """The whole tree of a function with its nested statements: equal only for the very same work."""
    unit = units("function f(a, b, rows) {" + source + " " * 60 + "}", path)[0]
    numbers = {name: position for position, name in enumerate(unit.parameters)}

    def whole(steps):
        return [(numbered(step, numbers), [(branch, whole(inner)) for branch, inner in step.blocks]) for step in steps]
    return whole(unit.steps)


@unittest.skipUnless(HAS_PARSER, "no tree-sitter packages: run with the python of the environment of raccode")
class UnitsTest(unittest.TestCase):
    def named(self, source, path="a.tsx"):
        return [(unit.kind, unit.name, unit.owner) for unit in units(source, path)]

    def test_functions_of_every_form_have_names(self):
        long_body = "{ start(one); return finish(two, three, four, five, six, seven) }"
        source = "\n".join((
            "export function plain(a) " + long_body,
            "const arrow = async (a) => " + long_body,
            "const wrapped = memo(forwardRef((props, ref) => " + long_body + "))",
            "class Box extends Base { async run(a) " + long_body + "; handle = (a) => " + long_body + " }",
            "const api = { load: (a) => " + long_body + ", save(a) " + long_body + " }",
            "module.exports.sent = function (a) " + long_body,
            "router.get('/x', auth, async (req, res) => " + long_body + ")",
            "export default (a) => " + long_body))
        self.assertEqual(self.named(source, "a.js"), [
            ("function", "plain", ""), ("function", "arrow", ""), ("function", "wrapped", ""),
            ("method", "Box.run", "Box"), ("method", "Box.handle", "Box"), ("function", "load", ""), ("function", "save", ""),
            ("function", "sent", ""), ("function", "router.get(/x)", ""), ("function", "default", "")])

    def test_component_hook_and_nested_function(self):
        source = """
            export function Card({ title, onClose }: Props) {
              const close = async () => { await save(title); onClose(title); notify('closed', title) }
              return <Box onClick={close}>{title}</Box>
            }
            export const useCard = (id: string) => { const a = useOne(id); const b = useTwo(id); return [a, b, id] }"""
        made = units(source)
        self.assertEqual([(unit.kind, unit.name, unit.is_nested) for unit in made], [
            ("component", "Card", False), ("function", "Card.close", True), ("hook", "useCard", False)])
        self.assertEqual(made[0].parameters, ("title", "onClose"))
        self.assertEqual((made[0].line, made[0].end_line), (2, 5))

    def test_marks(self):
        def marks(source, name="Box.run"):
            return next(sorted(unit.marks) for unit in units(source) if unit.name == name)
        method = "class Box extends Base {{ {}run(a) {{ {}; return finish(a, one, two, three, four, five, six) }} }}"
        self.assertEqual(marks(method.format("", "start(a)")), [])
        self.assertEqual(marks(method.format("async ", "await start(a)")), ["async"])
        self.assertEqual(marks(method.format("async ", "for await (const x of a) start(x)")), ["async"])
        self.assertEqual(marks(method.format("", "useIt(async () => { await start(a); stop(a) })")), [])
        self.assertEqual(marks(method.format("", "super.run(a)")), ["super"])
        self.assertEqual(marks(method.format("", "super.stop(a)")), [])
        self.assertEqual(marks(method.format("@Get('x') ", "start(a)")), ["decorated"])
        self.assertEqual(marks("class Box extends Base { constructor(a) { super(a, one, two); this.a = finish(a, three) } }",
                               "Box.constructor"), ["super"])

    def test_class_without_a_name_of_its_own(self):
        method = "class { run(a) { start(a); return finish(a, one, two, three, four, five, six) } }"
        for source, name in (("export default " + method, "default"), ("const Box = " + method, "Box")):
            with self.subTest(source):
                self.assertEqual(self.named(source), [("method", name + ".run", name)])
                self.assertEqual([found[0] for found in script.classes_of(script.parse_script("a.ts", source.encode()))], [name])

    def test_function_given_to_a_hook_is_no_hook(self):
        source = "useEffect(() => { start(one); return finish(two, three, four, five, six, seven) }, [])"
        self.assertEqual(self.named(source), [("function", "useEffect()", "")])

    def test_overload_and_short_function_are_no_units(self):
        self.assertEqual(units("function a(x: string): void;\nconst b = (x) => x"), [])

    def test_classes_and_their_bases(self):
        for path, source, bases in (
                ("a.ts", "export class Box extends Base<T> implements Shape { a = 1 }", ["Base"]),
                ("a.ts", "abstract class Box extends lib.Base {}", ["lib.Base"]), ("a.ts", "class Box implements Shape {}", []),
                ("a.js", "class Box extends Base {\n}", ["Base"]), ("a.js", "const make = () => class Box {}", [])):
            with self.subTest(source):
                found = script.classes_of(script.parse_script(path, source.encode("utf-8")))
                self.assertEqual(found, [["Box", 1, source.count("\n") + 1, bases]])

    def test_method_of_a_prototype(self):
        source = "Box.prototype.run = function (a) { start(a); return finish(a, one, two, three, four, five, six) }"
        self.assertEqual(self.named(source, "a.js"), [("function", "run", "")])

    def test_generated_code_nested_too_deep_is_left_out(self):
        whole = "function whole(a) { start(a); return finish(a, one, two, three, four, five) }"
        deep = "function deep(a) { return " + "f(" * 3000 + "a" + ")" * 3000 + " }"
        self.assertEqual([unit.name for unit in units(deep + "\n" + whole)], ["whole"])

    def test_file_with_a_gap_keeps_the_other_functions(self):
        source = "const @@@ = ;\nfunction whole(a) { start(a); return finish(a, one, two, three, four, five) }"
        self.assertIn("whole", [unit.name for unit in units(source)])


@unittest.skipUnless(HAS_PARSER, "no tree-sitter packages: run with the python of the environment of raccode")
class StepsTest(unittest.TestCase):
    def test_the_same_work_written_two_ways_is_one_tree(self):
        pairs = {
            "a loop and map": ("const out = []; for (const x of rows) { out.push(x.id) } send(out)",
                           "const ids = rows.map(row => row.id); send(ids)"),
            "filter and map, a loop with if": ("const out = []; for (const x of rows) { if (x.ok) { out.push(x.id) } } send(out)",
                                        "send(rows.filter(r => r.ok).map(q => q.id))"),
            "forEach and for": ("rows.forEach(row => { if (!row.ok) return; send(row, a); log(row) })",
                              "for (const row of rows) { if (!row.ok) continue; send(row, a); log(row) }"),
            "an early exit and else": ("if (!a) { return b } start(a); return a.id",
                                    "if (a) { start(a); return a.id } else { return b }"),
            "a template and a sum": ("send(`/x/${a}/y`)", "send('/x/' + a + '/y')"),
            "?. and without it": ("send(a?.b?.c)", "send(a.b.c)"),
            "some and a loop": ("return rows.some(x => x.ok)", "for (const x of rows) { if (x.ok) return true } return false"),
            "destructuring and a field": ("const { id: key } = a; send(key, b)", "const key = a.id; send(key, b)"),
            "switch and if": ("switch (a) { case 1: send(b); break; default: log(b) }", "if (a === 1) { send(b) } else { log(b) }"),
            "&& and if": ("a && send(b)", "if (a) send(b)"),
            "x = x + 1 and +=": ("let n = b; n = n + a.x; send(n, n)", "let n = b; n += a.x; send(n, n)"),
            "types": ("const x = (a as Thing).value!; send(x, b)", "const x = a.value; send(x, b)"),
            "function and an arrow": ("send(function (x) { return x.id })", "send(x => x.id)"),
            "undefined and null": ("send(a === undefined, b)", "send(a === null, b)"),
            "void 0 and undefined": ("send(a === void 0, b)", "send(a === undefined, b)"),
            "a field in the parameter of map": ("send(rows.map(({ id }) => id))", "send(rows.map(row => row.id))"),
            "a field under another name": ("send(rows.map(({ id: key }) => key))", "send(rows.map(row => row.id))"),
            "a field in the parameter of filter and map": ("send(rows.filter(({ ok }) => ok).map(({ id }) => id))",
                                              "send(rows.filter(r => r.ok).map(r => r.id))"),
            "a field in for": ("for (const { id } of rows) send(id, b)", "for (const row of rows) send(row.id, b)"),
            "a field in forEach": ("rows.forEach(({ id }) => { send(id, b) })", "for (const row of rows) { send(row.id, b) }"),
            "a field in then": ("a.then(({ data }) => send(data))", "a.then(answer => send(answer.data))"),
            "a field in catch": ("try { send(a) } catch ({ message }) { log(message) }",
                             "try { send(a) } catch (error) { log(error.message) }"),
            "a field in the body of a handler": ("rows.map(({ id }) => <A go={() => { start(id); stop(b) }} />)",
                                        "rows.map(row => <A go={() => { start(row.id); stop(b) }} />)"),
            "a pair in for and forEach": ("for (const [x, y] of rows) send(x, y)", "rows.forEach(([x, y]) => send(x, y))"),
            "return with a call in forEach": ("rows.forEach(r => { log(r); return r.ok && send(r) })",
                                           "for (const r of rows) { log(r); if (r.ok) send(r) }"),
            "continue in a for with a counter": ("for (let i = 0; i < a; i++) { if (rows[i]) continue; send(i) }",
                                            "let i = 0; while (i < a) { if (rows[i]) { i++; continue } send(i); i++ }"),
            "break of a loop inside switch": ("switch (a) { case 1: for (const r of rows) { if (r) break; send(r) } }",
                                          "if (a === 1) { for (const r of rows) { if (r) break; send(r) } }"),
            "the same name in an inner function": ("send(rows.map(({ id }) => b.map(id => id.x)))", "send(rows.map(r => b.map(q => q.x)))"),
            "the same name inside the body": ("send(rows.map(({ id }) => () => { const id = b(); start(id); stop(id) }))",
                                      "send(rows.map(r => () => { const q = b(); start(q); stop(q) }))"),
            "the same name in an inner loop": ("send(rows.map(({ id }) => () => { for (const id of b) { send(id); log(id) } }))",
                                         "send(rows.map(r => () => { for (const q of b) { send(q); log(q) } }))"),
            "a field and the same name deeper": ("send(rows.map(({ id }) => () => { start(id); b.map(id => id.x) }))",
                                        "send(rows.map(r => () => { start(r.id); b.map(q => q.x) }))"),
            "a field after an inner function": ("send(rows.map(({ id }) => [b.map(x => x.y), id]))",
                                             "send(rows.map(r => [b.map(x => x.y), r.id]))"),
            "fields of two functions": ("send(rows.map(({ id }) => b.map(({ x }) => x + id)))",
                                  "send(rows.map(r => b.map(q => q.x + r.id)))"),
            "?? and a check for null": ("send(a ?? b)", "send(a == null ? b : a)"),
            "a label of the nearest loop": ("x: for (const r of rows) { if (r) break x; send(r) }",
                                       "for (const r of rows) { if (r) break; send(r) }"),
            "the name of a label": ("x: for (const r of rows) for (const q of r) { if (q) continue x; send(q) }",
                          "y: for (const r of rows) for (const q of r) { if (q) continue y; send(q) }"),
            "break to a label inside switch": ("x: for (const r of rows) { switch (r) { case 1: if (a) break x; send(r) } log(r) }",
                                             "for (const r of rows) { if (r === 1) { if (a) break; send(r) } log(r) }"),
            "try as the exit of a case": (
                "switch (a) { case 1: try { return b } catch { return a } case 2: send(b) }",
                "if (a === 1) { try { return b } catch { return a } } else if (a === 2) { send(b) }"),
            "if with an exit in both branches of a case": (
                "switch (a) { case 1: if (b) { return 1 } else { return 2 } case 2: send(b) }",
                "if (a === 1) { if (b) { return 1 } else { return 2 } } else if (a === 2) { send(b) }"),
            "!! in a part of a condition": ("if (!!a && b) send(b)", "if (a && b) send(b)"),
            "!! in filter": ("send(rows.filter(r => !!r.x))", "send(rows.filter(r => r.x))"),
            "return of a function inside forEach": (
                "rows.forEach(r => { log(r); on(() => { log(a); return b }) })",
                "for (const r of rows) { log(r); on(() => { log(a); return b }) }"),
            "a handler under a condition": ("a && on(() => { start(a); stop(b) })", "if (a) { on(() => { start(a); stop(b) }) }"),
            "a computed key": ("const { [b]: x } = a; send(x)", "send(a[b])"),
            "!! in a condition": ("if (!!a) send(b)", "if (a) send(b)"),
            "void before a call": ("void send(a, b)", "send(a, b)"),
            "a sum before a text": ("send(a + b + ' EUR')", "send(`${a + b} EUR`)"),
        }
        for name, (first, second) in pairs.items():
            with self.subTest(name):
                self.assertEqual(shape(first), shape(second), "\n".join((*body(first), "--", *body(second))))

    def test_other_work_is_another_tree(self):
        pairs = (
            ("send(a.id)", "send(a.name)"), ("send(a, b)", "send(b)"), ("send(a, b)", "send(b, a)"),
            ("return a < 3", "return a <= 3"), ("return a - b", "return a + b"), ("send(-1)", "send(1)"),
            ("return a && b", "return a || b"), ("return a ?? b", "return a || b"), ("send(a ?? 1)", "send(a ?? 2)"),
            ("return a instanceof b", "return a in b"), ("send(typeof a)", "send(delete a)"), ("throw a", "return a"),
            ("return super.x", "return this.x"), ("send(...a)", "send(a)"), ("send`x ${a}`", "send()"),
            # markup
            ("return <A x={1} />", "return <B x={1} />"), ("return <A x={1} />", "return <A y={1} />"),
            ("return <A>one</A>", "return <A>two</A>"),
            # blocks
            ("if (a) send(b)", "if (a) launch(b, rows, 1)"), ("a ? send(b) : stop(b)", "a ? send(b) : stop(a)"),
            ("try { send(a) } finally { stop(b) }", "try { send(a) } finally { stop(a) }"),
            ("try { send(a) } catch (e) { log(e) }", "try { send(a) } catch (e) { log(a) }"),
            # a field of a pattern
            ("send(rows.map(({ id }) => id))", "send(rows.map(({ name }) => name))"),
            ("send(rows.map(({ id }) => id))", "send(rows.map(id => id))"),
            ("send(rows.map(([x]) => x))", "send(rows.map(([, x]) => x))"),
            ("for (const { id } of rows) send(id)", "for (const { price } of rows) send(price)"),
            ("a.then(({ data }) => send(data))", "a.then(({ error }) => send(error))"),
            ("a.then(({ data }) => { log(b); send(data) })", "a.then(({ error }) => { log(b); send(error) })"),
            ("try { send() } catch ({ message }) { log(message) }", "try { send() } catch ({ name }) { log(name) }"),
            ("rows.forEach((x, y) => send(x, y))", "for (const [x, y] of rows) send(x, y)"),
            ("for (const { x, y } of rows) send(x, y)", "for (const [x, y] of rows) send(x, y)"),
            ("const { x: { y } } = a; send(y)", "const { y } = a; send(y)"),
            ("const { x, ...y } = a; send(x, y)", "const { x, y } = a; send(x, y)"),
            ("const [{ x }, ...y] = a; send(x, y)", "const [{ x }, y] = a; send(x, y)"),
            ("send(rows.map(({ x, ...y }) => y))", "send(rows.map(({ z, ...y }) => y))"),
            ("send(rows.map(({ x, ...y }) => y))", "send(rows.map(({ ...y }) => y))"),
            ("const { x: { y } } = a; send(y)", "const { z: { y } } = a; send(y)"),
            ("return rows.map(({ Icon }) => <Icon/>)", "return rows.map(({ Logo: Icon }) => <Icon/>)"),
            ("send(a == null ? 1 : b)", "send(b == null ? 1 : b)"), ("send(a !== null ? b : 1)", "send(b ?? 1)"),
            ("send(a.x == null ? 1 : b.x)", "send(b.x ?? 1)"),
            # a default
            ("const { x = 1 } = a; send(x)", "const { x = 2 } = a; send(x)"),
            ("const g = ({ x = 1 }) => { log(x); send(x) }", "const g = ({ x = 2 }) => { log(x); send(x) }"),
            ("const g = (x = 1) => send(x)", "const g = (x = 2) => send(x)"),
            ("const g = (...x) => { log(x); send(x) }", "const g = (x) => { log(x); send(x) }"),
            # a position in an array
            ("const [, x] = useState(a); send(x)", "const [x] = useState(a); send(x)"),
            ("const [, , { x }] = a; send(x)", "const [{ x }] = a; send(x)"), ("send([, a])", "send([a])"),
            # where the work goes on
            ("x: for (const r of rows) { for (const q of r) { if (q) break x; send(q) } }",
             "x: for (const r of rows) { for (const q of r) { if (q) break; send(q) } }"),
            ("x: for (const r of rows) { for (const q of r) { if (q) continue x; send(q) } }",
             "x: for (const r of rows) { for (const q of r) { if (q) continue; send(q) } }"),
            ("x: { if (a) break x; send(b) } log(a)", "x: { if (a) break x; send(b); log(a) }"),
            ("switch (a) { case 1: send(b); case 2: log(b); break }",
             "switch (a) { case 1: send(b); break; case 2: log(b); break }"),
            ("for (const r of rows) { switch (r) { case 1: if (a) break; send(r) } log(r) }",
             "for (const r of rows) { if (r === 1) { if (a) break; send(r) } log(r) }"),
            ("switch (a) { case 1: send(b); break; default: log(b) }", "switch (a) { case 1: send(b); break }"),
            ("switch (a) { case 1: case 2: send(b) }", "switch (a) { case 2: send(b) }"),
            ("rows.forEach(r => { for (const q of r) { if (q) return; send(q) } })",
             "rows.forEach(r => { for (const q of r) { if (q) continue; send(q) } })"),
            ("rows.forEach(r => { for (const q of r) { if (q) return; send(q) } })",
             "for (const r of rows) { for (const q of r) { if (q) return; send(q) } }"),
            ("switch (a) { default: log(b); break; case 2: }", "log(b)"),
            ("rows.forEach((r = b) => { send(r); log(r) })", "for (const r of rows) { send(r); log(r) }"),
            ("rows.forEach(r => { log(r); on(() => { log(a); return b }) })", "rows.forEach(r => { log(r); on(() => { log(a) }) })"),
            ("rows.forEach(async r => { await send(r); log(r) })", "for (const r of rows) { await send(r); log(r) }"),
            ("for (let i = 0; i < a; i++) { if (b) continue; send(i) }",
             "let i = 0; while (i < a) { if (b) continue; send(i); i++ }"),
            ("do { send(b) } while (a)", "while (a) { send(b) }"),
            ("for (const x in a) send(x)", "for (const x of a) send(x)"),
            # an operator
            ("return a.n += b", "return a.n -= b"), ("a.n += b", "a.n -= b"), ("a.n++", "a.n--"),
            ("send(rows[a++])", "send(rows[++a])"), ("send(a === void 0)", "send(a === 0)"), ("send(!!a)", "send(a)"),
            ("function* g() { log(a); yield* b }", "function* g() { log(a); yield b }"),
            ("send(new Date(a))", "send(Date(a))"), ("send(new Date(a))", "send(new Date(b))"), ("a.push(b)", "a.append(b)"),
            ("send(import.meta)", "send(new.target)"), ("send('n ' + (a + b))", "send('n ' + a + b)"),
            ("send({ get x() { return a } })", "send({ x() { return a } })"),
            ("send({ set x(v) { a = v } })", "send({ x(v) { a = v } })"),
            ("send(rows.find(r => r.ok))", "send(rows.filter(r => r.ok))"),
            ("send(rows.map(r => r.x))", "send(rows.flatMap(r => r.x))"),
            ("send(rows.some(r => r.x))", "send(rows.every(r => r.x))"),
            ("send(rows.filter(r => r.a).map(r => r.x))", "send(rows.filter(r => r.b).map(r => r.x))"),
            # code that is in one of them only
            ("rows.forEach(r => { log(r); return r.ok && send(r) })", "rows.forEach(r => { log(r) })"),
            ("const g = (x = () => { start(a); stop(b) }) => { log(x); send(x) }",
             "const g = (x = () => { stop(a); start(b) }) => { log(x); send(x) }"),
            ("class X extends A { run() { send(a) } }", "class X extends B { run() { send(a) } }"),
            ("a && on(() => { start(a); stop(b) })", "a && on(() => { stop(a); start(b) })"),
            ("enum E { A = 1 }", "enum E { A = 2 }"), ("send(class { x = 1 })", "send(class { x = 2 })"),
        )
        for first, second in pairs:
            with self.subTest(first):
                self.assertNotEqual(shape(first), shape(second), "\n".join(body(first)))

    def test_default_of_a_parameter_of_the_function(self):
        def steps(parameter):
            return lines(units("function f({}) {{ start(size); return finish(size, one, two, three, four) }}".format(parameter))[0].steps)
        self.assertEqual(steps("size = 10")[0], "default size' 10")
        self.assertEqual(steps("{ size = 10 }")[0], "default size' 10")
        self.assertEqual(steps("{ size = () => { stop(one); stop(two) } }")[:3], ["def #1' tuple()", "def:", " do call(stop, one)"])
        self.assertEqual(steps("{ size }")[0], "do call(start, size')")

    def test_function_given_to_a_call_gets_a_row(self):
        """Template fields of a component and of a named function are parameters, of a function for then() and map() fields of data."""
        work = "=> {{ start({0}, {1}); return finish({0}, one, two, three) }}"

        def tree(before, first, second, after=")"):
            unit = units(before + "({ " + first + ", " + second + " }) " + work.format(first, second) + after)[0]
            return [step.key for step in unit.steps]
        for before, after in (("load(a).then(", ")"), ("const made = rows.map(", ")"), ("rows.forEach(", ")"),
                              ("const made = OPTIONS.map(", ")"), ("const made = Array.from(rows, ", ")"),
                              ("useMutation({ onSuccess: ", " })"), ("window.onmessage = ", ""),
                              ("const made = new Reader(", ")"), ("const made = Object.keys(a).map(", ")")):
            with self.subTest(before):
                self.assertNotEqual(tree(before, "data", "count", after), tree(before, "error", "status", after))
        for before, after in (("const save = ", ""), ("export default memo(", ")"), ("const f = _.debounce(", ")"),
                              ("const api = { save: ", " }"), ("const Card = memo(", ")"), ("const Card = React.memo(", ")"),
                              ("const Card = memo(forwardRef(", "))")):
            with self.subTest(before):
                self.assertEqual(tree(before, "data", "count", after), tree(before, "error", "status", after))

    def test_rest_of_a_parameter_remembers_what_it_leaves_out(self):
        def tree(parameter):
            return lines(units("const save = ({}) => {{ start(rest); return finish(rest, one, two, three, four) }}".format(parameter))[0].steps)
        self.assertEqual(tree("{ password, ...rest }")[0], "rest rest' 'password'")
        self.assertEqual(tree("{ token, ...rest }")[0], "rest rest' 'token'")

    def test_long_chain_of_defaults_stays_small(self):
        chain = " ?? ".join("a.x{}".format(number) for number in range(200))
        self.assertLess(units("function f(a) { return " + chain + " }")[0].steps[0].size, 1000)
        pattern = "x"
        for number in range(30):
            pattern = "{{ x{}: {} = b }}".format(number, pattern)
        self.assertLess(sum(step.size for step in units("function f(a, b) { const " + pattern + " = a; send(x); log(x) }")[0].steps), 1000)

    def test_call_is_not_written_twice(self):
        self.assertEqual("\n".join(body("const { x, y } = load(a).data; send(x, y)")).count("call(load"), 1)

    def test_default_with_a_body_is_there_once(self):
        found = body("const { run = () => { start(a); stop(b) } } = a; send(run)")
        self.assertEqual(sum(line.startswith("def #") for line in found), 1, found)
        found = body("const { run = 1 } = load(a); send(run)")
        self.assertEqual("\n".join(found).count("call(load"), 1, found)

    def test_position_of_a_row(self):
        self.assertEqual(body("rows.forEach((x, i) => { send(x); log(i) })")[0], "for tuple(i', x') call(enumerate, rows')")

    def test_callback_with_a_body_stands_before_its_statement(self):
        self.assertEqual(body("useEffect(() => { if (!a) return; start(a); stop(b) }, [a])"), [
            "def #1' tuple()", "def:", " if a'", " then:", "  do call(start, a')", "  do call(stop, b')",
            "do call(useEffect, #1', list(a'))"])

    def test_loops_and_errors(self):
        self.assertEqual(body("for (let i = 0; i < 9; i++) { send(i) }"), [
            "assign i' 0", "while Lt(i', 9)", "loop:", " do call(send, i')", " augment:Add i' 1"])
        self.assertEqual(body("try { send(a) } catch (e) { log(e) } finally { stop() }"), [
            "try", "try:", " do call(send, a')", "handlers:", " except empty() e'", " except:", "  do call(log, e')",
            "last:", " finally", " finally:", "  do call(stop)"])

    def test_markup(self):
        self.assertEqual(body("return <Box.Row title=\"x\" wide {...a}>{b && <I/>} text </Box.Row>"), [
            "element:Box.Row kw:title('x') kw:wide(True) star(a')", "children:", " if b'", " then:", "  element:I", " show 'text'"])

    def test_several_names_of_one_call(self):
        self.assertEqual(body("const { data, error = 1 } = useQuery(a); send(data, error, data, error)"), [
            "assign #1' call(useQuery, a')", "assign data' attr:data(#1')",
            "assign error' coalesce(attr:error(#1'), 1)",
            "do call(send, data', error', data', error')"])

    def test_every_statement_and_expression_is_read(self):
        source = """
            label: while (a) { break label }
            do { a -= 1 } while (a > 0)
            for (const key in b) { delete b[key] }
            const re = /x+/g.test(a), t = typeof a, v = void 0, m = new Map([[1, 2]]), s = sql`select ${a}`
            const o = { ...a, [b]: 1, 'k-1': 2, rows, get g() { return 1 }, async run() { await a(); b() } }
            let u; ({ u } = a); [a, b] = [b, a]; a ||= 1; b = a, u = b
            class Inner { x = 1 }
            enum E { A }
            type T = string
            function inner(x = 1, ...rest) { yield_(x); return rest }
            if (a) b(); else if (b) a(); else { inner() }
            throw new Error(a ? 'x' : `y${b}`)"""
        self.assertGreater(len(body(source)), 30)
        self.assertGreater(len(body(source.replace("enum E { A }", "").replace("type T = string", ""), "a.js")), 30)


@unittest.skipUnless(HAS_PARSER, "no tree-sitter packages: run with the python of the environment of raccode")
class FilesTest(unittest.TestCase):
    def test_bundle_is_made_by_a_tool(self):
        self.assertTrue(script.is_made_by_a_tool(b"var a=1;" * 2000))
        self.assertFalse(script.is_made_by_a_tool(b"const a = 1\n" * 2000))
        self.assertFalse(script.is_made_by_a_tool(b"send(" + b"a, " * 200 + b"a)"))   # one long line a person wrote


if __name__ == "__main__":
    unittest.main()
