"""A deliberately small interpreter for local business functions, not a Python REPL.

Only data flows through this tree walker. It neither compiles user code nor resolves
attributes or names through Python's execution environment.
"""
import ast
import json
import math
import operator
import sys

try:
    import resource
except ImportError:  # Windows 没有 resource 模块；CPU 上限由调用方的 5 秒超时兜底
    resource = None


class Invalid(Exception):
    pass


class Violation(Exception):
    pass


class Returned(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Invalid(message)


BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Gt: operator.gt, ast.GtE: operator.ge,
           ast.Lt: operator.lt, ast.LtE: operator.le, ast.In: lambda x, y: x in y,
           ast.NotIn: lambda x, y: x not in y, ast.Is: operator.is_, ast.IsNot: operator.is_not}
UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Not: operator.not_}
CALLS = {"len": len, "abs": abs, "round": round, "sum": sum, "min": min, "max": max,
         "sorted": sorted, "int": int, "float": float, "str": str, "bool": bool, "any": any, "all": all}
METHODS = {"get", "keys", "values", "items", "append"}
NODES = {ast.Assign, ast.If, ast.For, ast.AugAssign, ast.Raise, ast.Return, ast.Expr,
         ast.Load, ast.Store, ast.Name, ast.Constant, ast.Subscript, ast.List, ast.Tuple, ast.Dict,
         ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.BinOp, ast.Compare, ast.IfExp, ast.Call, ast.Attribute,
         ast.ListComp, ast.GeneratorExp, ast.DictComp, ast.comprehension, ast.JoinedStr, ast.FormattedValue,
         *BINARY, *UNARY, *COMPARE}
NUMERIC = (int, float)


def parse(code, source):
    module = ast.parse(source)
    require(len(module.body) == 1 and isinstance(module.body[0], ast.FunctionDef), "请只定义一个业务函数")
    fn = module.body[0]
    params = fn.args
    require(fn.name == code and code not in CALLS and code not in ("ValueError", "snapshot", "arguments")
            and not fn.decorator_list and not getattr(fn, "type_params", None)
            and not (params.defaults or params.kw_defaults or params.kwarg or params.vararg
                     or params.posonlyargs or params.kwonlyargs)
            and [a.arg for a in params.args] == ["snapshot", "arguments"]
            and all(isinstance(t, ast.Name) and t.id == "dict"
                    for t in (params.args[0].annotation, params.args[1].annotation, fn.returns)),
            "签名应为 def " + code + "(snapshot: dict, arguments: dict) -> dict")
    nodes = [node for statement in fn.body for node in ast.walk(statement)]
    require(len(nodes) <= 1800, "函数过于复杂，请精简")
    require(any(isinstance(n, ast.Return) for n in nodes), "需要返回 result 字典")
    for n in nodes:
        line = "第 %s 行，" % getattr(n, "lineno", fn.lineno)
        require(type(n) in NODES, line + "不支持 " + type(n).__name__)
        if isinstance(n, ast.Constant):
            require(type(n.value) in (type(None), bool, int, float, str), line + "常量须为 JSON 值")
        elif isinstance(n, ast.Name):
            require(not n.id.startswith("_"), line + "不能使用内部名称")
            if isinstance(n.ctx, ast.Store):
                require(n.id not in CALLS and n.id not in ("snapshot", "arguments", "ValueError"),
                        line + "不能重定义输入或内置名称")
        elif isinstance(n, (ast.For, ast.comprehension)):
            require(isinstance(n.target, ast.Name) and not (getattr(n, "is_async", False)
                    or getattr(n, "orelse", [])), line + "请按单个变量遍历，不支持 for-else")
        elif isinstance(n, ast.Assign):
            require(len(n.targets) == 1 and isinstance(n.targets[0], ast.Name), line + "仅支持局部变量赋值")
        elif isinstance(n, ast.AugAssign):
            require(isinstance(n.target, ast.Name), line + "只能更新局部变量")
        elif isinstance(n, ast.Call):
            require(not n.keywords and ((isinstance(n.func, ast.Name)
                    and (n.func.id in CALLS or n.func.id == "ValueError"))
                    or (isinstance(n.func, ast.Attribute) and n.func.attr in METHODS)),
                    line + "只允许调用受支持的内置函数和集合操作")
        elif isinstance(n, ast.Attribute):
            require(n.attr in METHODS, line + "不能读取该属性")
        elif isinstance(n, ast.Raise):
            require(isinstance(n.exc, ast.Call) and isinstance(n.exc.func, ast.Name)
                    and n.exc.func.id == "ValueError" and len(n.exc.args) == 1
                    and n.cause is None, line + "请用 raise ValueError('原因') 返回业务违规")
        elif isinstance(n, ast.FormattedValue):
            require(n.format_spec is None and n.conversion == -1, line + "只支持简单字符串插值")
        elif isinstance(n, (ast.ListComp, ast.GeneratorExp, ast.DictComp)):
            require(len(n.generators) == 1, line + "推导式仅支持一层循环")
        elif isinstance(n, ast.Dict):
            require(None not in n.keys, line + "不允许字典展开")
    return fn.body


def scalar(value):
    require(type(value) in (type(None), bool, int, float, str), "此处应使用文本、数字或布尔值")
    if type(value) is int:
        require(value.bit_length() <= 256, "整数过大")
    elif type(value) is float:
        require(math.isfinite(value), "结果不是有限数值")
    elif type(value) is str:
        require(len(value) <= 16384, "单段文本过长")
    return value


def number(value):
    require(type(value) in NUMERIC, "运算需要数值")
    return scalar(value)


def arithmetic(op, left, right):
    if isinstance(op, ast.Add) and type(left) is str and type(right) is str:
        return scalar(left + right)
    return scalar(BINARY[type(op)](number(left), number(right)))


class Machine:
    def __init__(self, inputs):
        self.scope = inputs
        self.budget = 100000
        self.line = 0
        self.items = 0
        self.text_size = 0
        self.writable_lists = set()

    def tick(self, node, cost=1):
        self.line = getattr(node, "lineno", self.line)
        self.budget -= cost
        require(self.budget >= 0, "计算量超过上限，请精简循环")

    def collection(self, obj):
        require(type(obj) in (list, dict, tuple, str), "需要列表、字典或文本")
        require(len(obj) <= 10000, "集合过大")
        return obj

    def allocated(self, values):
        self.items += len(values)
        require(self.items <= 60000, "新建集合的元素总数超限")
        if isinstance(values, list):
            self.writable_lists.add(id(values))
        return values

    def simple_text(self, value):
        text = str(scalar(value))
        self.text_size += len(text)
        require(self.text_size <= 1_000_000, "文本总量超限")
        return text

    def statement(self, node):
        self.tick(node)
        if isinstance(node, ast.If):
            self.block(node.body if self.expr(node.test) else node.orelse)
        elif isinstance(node, ast.For):
            for el in self.collection(self.expr(node.iter)):
                self.scope[node.target.id] = el
                self.block(node.body)
        elif isinstance(node, ast.Assign):
            self.scope[node.targets[0].id] = self.expr(node.value)
        elif isinstance(node, ast.AugAssign):
            name = node.target.id
            self.scope[name] = arithmetic(node.op, self.scope[name], self.expr(node.value))
        elif isinstance(node, ast.Raise):
            reason = self.expr(node.exc.args[0])
            require(isinstance(reason, str) and 0 < len(reason.strip()) <= 500, "请填写 1 至 500 字的违规原因")
            raise Violation(reason.strip())
        elif isinstance(node, ast.Return):
            raise Returned(self.expr(node.value))
        elif isinstance(node, ast.Expr):
            self.expr(node.value)
        else:
            raise Invalid("不支持该语句")

    def block(self, statements):
        for item in statements:
            self.statement(item)

    def comprehension(self, node):
        gen, = node.generators
        source = self.collection(self.expr(gen.iter))
        is_map = isinstance(node, ast.DictComp)
        values = {} if is_map else []
        original = self.scope
        self.scope = original.copy()
        try:
            for entry in source:
                self.tick(node)
                self.scope[gen.target.id] = entry
                if all(self.expr(test) for test in gen.ifs):
                    if is_map:
                        key = self.expr(node.key)
                        require(isinstance(key, str), "字典键必须是文本")
                        values[key] = self.expr(node.value)
                    else:
                        values.append(self.expr(node.elt))
            return self.allocated(values)
        finally:
            self.scope = original

    def expr(self, n):
        self.tick(n)
        if isinstance(n, ast.Constant):
            return scalar(n.value)
        if isinstance(n, ast.Name):
            require(n.id in self.scope, "未定义变量 " + n.id)
            return self.scope[n.id]
        if isinstance(n, (ast.List, ast.Tuple)):
            return self.allocated([self.expr(x) for x in n.elts])
        if isinstance(n, ast.Dict):
            result = {}
            for key, item in zip(n.keys, n.values):
                name = self.expr(key)
                require(isinstance(name, str), "字典键必须是文本")
                result[name] = self.expr(item)
            return self.allocated(result)
        if isinstance(n, (ast.ListComp, ast.GeneratorExp, ast.DictComp)):
            return self.comprehension(n)
        if isinstance(n, ast.Subscript):
            obj, key = self.expr(n.value), self.expr(n.slice)
            require(type(obj) in (list, tuple, dict, str) and type(key) in (str, int), "下标或对象类型不正确")
            return obj[key]
        if isinstance(n, ast.BoolOp):
            for part in n.values:
                result = self.expr(part)
                if bool(result) == isinstance(n.op, ast.Or):
                    break
            return result
        if isinstance(n, ast.IfExp):
            return self.expr(n.body if self.expr(n.test) else n.orelse)
        if isinstance(n, ast.BinOp):
            return arithmetic(n.op, self.expr(n.left), self.expr(n.right))
        if isinstance(n, ast.UnaryOp):
            return scalar(UNARY[type(n.op)](self.expr(n.operand)))
        if isinstance(n, ast.Compare):
            left = self.expr(n.left)
            for op, rhs in zip(n.ops, n.comparators):
                right = self.expr(rhs)
                if not COMPARE[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(n, ast.Call):
            return self.call(n)
        if isinstance(n, ast.JoinedStr):
            parts = [self.simple_text(self.expr(v.value) if isinstance(v, ast.FormattedValue)
                                      else v.value) for v in n.values]
            return scalar("".join(parts))
        raise Invalid("表达式不受支持，请检查函数名或方法调用")

    def call(self, n):
        if isinstance(n.func, ast.Attribute):
            obj = self.expr(n.func.value)
            method = n.func.attr
            args = [self.expr(arg) for arg in n.args]
            if method == "append" and isinstance(obj, list) and len(args) == 1:
                require(id(obj) in self.writable_lists, "原始输入只读，请新建列表")
                require(len(obj) < 10000, "列表长度超限")
                obj.append(args[0])
                return None
            require(isinstance(obj, dict), "字典方法需要字典对象")
            if method == "get":
                return obj.get(*args)
            require(not args and method in ("keys", "values", "items"), "字典方法或参数错误")
            self.tick(n, len(obj))
            if method == "items":
                return self.allocated(list(obj.items()))
            return self.allocated(list(obj.keys() if method == "keys" else obj.values()))
        name = n.func.id
        args = [self.expr(item) for item in n.args]
        require(name in CALLS, "只能在 raise 中使用 ValueError")
        if name == "len":
            value, = args
            return len(self.collection(value))
        if name in ("int", "float", "str", "bool"):
            value, = args
            if name == "str":
                return self.simple_text(value)
            if name == "bool":
                return bool(value)
            return scalar(CALLS[name](scalar(value)))
        if name in ("round", "abs"):
            return scalar(CALLS[name](*(number(v) for v in args)))
        if name in ("min", "max") and len(args) > 1:
            return CALLS[name](scalar(v) for v in args)
        value, = args
        seq = self.collection(value)
        self.tick(n, len(seq))
        if name == "sorted":
            return self.allocated(sorted(scalar(v) for v in seq))
        if name == "sum":
            return scalar(sum(number(v) for v in seq))
        if name in ("min", "max"):
            return CALLS[name](scalar(v) for v in seq)
        return CALLS[name](seq)

def reply(value):
    # Stream through a bounded encoder. Nested lists may share references or be cyclic.
    out = bytearray()
    for chunk in json.JSONEncoder(allow_nan=False, ensure_ascii=False).iterencode(value):
        out.extend(chunk.encode("utf-8"))
        require(len(out) < 240 * 1024, "输出超出 240 KiB")
    sys.stdout.buffer.write(out)


def evaluate(machine, statements):
    try:
        machine.block(statements)
    except Returned as stop:
        obj = stop.args[0]
        require(isinstance(obj, dict) and set(obj) == {"result"} and isinstance(obj["result"], dict),
                "函数须返回仅包含 result 字典的对象")
        return obj
    raise Invalid("当前分支缺少 return")


def check_base(request, statements, base):
    """Only the trusted base sees this callback. The guest always sees plain data."""
    snapshot, args = request["snapshot"], request["arguments"]
    budget = 100000

    def can_add(plan, item, destination):
        nonlocal budget
        original = args.get("proposal") or {}
        proposal = dict(original) if "assignments" in original else {}
        proposal["assignments"] = {**plan, item: destination}
        trial = {**args, "operation": "validate", "proposal": proposal}
        trial.pop("plans", None)
        probe = Machine({"snapshot": snapshot, "arguments": trial})
        probe.budget = budget
        try:
            evaluate(probe, statements)
        except Violation:
            return False
        except (ValueError, TypeError, KeyError, IndexError, ArithmeticError) as err:
            raise Invalid("追加方案试算失败，请核对扩展函数的数据访问和计算") from err
        finally:
            budget = probe.budget
        return True

    try:
        return base(snapshot, {**request["base_arguments"], "_can_add": can_add})
    except ValueError as err:
        raise Violation(str(err)) from None


def main():
    machine = None
    try:
        if resource is not None:
            resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
            if sys.platform.startswith("linux"):
                resource.setrlimit(resource.RLIMIT_AS, (192 << 20, 192 << 20))
        request = json.load(sys.stdin)
        statements = parse(request["code"], request["source"])
        if request["snapshot"] is None:
            reply({"result": {}})
            return
        if "base_arguments" in request:
            reply(check_base(request, statements, _compiled_base))
            return
        machine = Machine({"snapshot":request["snapshot"], "arguments":request["arguments"]})
        reply(evaluate(machine, statements))
    except Violation as err:
        reply({"violation":str(err)})
    except SyntaxError as err:
        reply({"error":"第 %s 行，请检查语法或缩进" % err.lineno})
    except Exception as err:
        detail = str(err) if isinstance(err, Invalid) else {
            KeyError:"缺少字典字段或变量", TypeError:"参数或数据类型不正确",
            ZeroDivisionError:"除数不能为零", IndexError:"列表下标越界",
            RecursionError:"结构嵌套过深", ValueError:"数据或返回格式不正确",
            MemoryError:"超过内存限制",
        }.get(type(err), "请检查表达式、输入数据或计算量")
        prefix = "第 %d 行，" % machine.line if machine and machine.line else ""
        reply({"error":prefix + detail[:500]})


if __name__ == "__main__":
    main()
