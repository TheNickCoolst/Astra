"""
Calculator skill.
"""
import ast
import operator as op

# supported operators
_operators = {
    ast.Add: op.add,
    ast.Sub: op.sub,
    ast.Mult: op.mul,
    ast.Div: op.truediv,
    ast.Pow: op.pow,
    ast.USub: op.neg,
}

def _eval(node):
    if isinstance(node, ast.Num):
        return node.n
    elif isinstance(node, ast.BinOp):
        return _operators[type(node.op)](_eval(node.left), _eval(node.right))
    elif isinstance(node, ast.UnaryOp):
        return _operators[type(node.op)](_eval(node.operand))
    else:
        raise TypeError(node)

def run(expression: str) -> dict:
    try:
        node = ast.parse(expression, mode='eval').body
        result = _eval(node)
        return {"expression": expression, "result": result}
    except Exception as e:
        return {"expression": expression, "error": str(e)}
