"""Expressions de la rule de décision, écrites en texte et lues sans eval (sûr).

Syntaxe (celle de Python, réduite) :
    snout.p > 0.8                     confiance d'un marqueur (aussi .x et .y)
    snout                             vrai si le marqueur est présent (p >= confiance minimale)
    count(snout, left_ear, right_ear, p=0.8) >= 2
                                      nombre de marqueurs avec une confiance >= 0.8
    and, or, not, xor(a, b, ...)      logique ; comparaisons < <= > >= == != ; + - * /
Point de référence (où est l'animal) :
    snout                             position du marqueur s'il est présent
    mean(snout, left_ear, right_ear)  moyenne des marqueurs présents, pondérée par leur confiance

Une pose est un dict : nom du marqueur -> (x, y, p).
"""
import ast

FUNCTIONS = ("count", "mean", "xor")
ATTRIBUTES = ("p", "x", "y")


class ExpressionError(ValueError):
    pass


def compileDecision(text: str, markers: list[str], minConfidence: float):
    """Renvoie une fonction pose -> bool. Une expression vide vaut toujours vrai."""
    if not text.strip():
        return lambda pose: True
    tree = _parse(text, markers)
    return lambda pose: bool(_Evaluator(pose, minConfidence).value(tree.body, asBool=True))


def compileReference(text: str, markers: list[str], minConfidence: float):
    """Renvoie une fonction pose -> (x, y) ou None. Vide = moyenne de tous les marqueurs présents."""
    if not text.strip():
        text = f"mean({', '.join(markers)})" if markers else "mean()"
    tree = _parse(text, markers)

    def reference(pose):
        value = _Evaluator(pose, minConfidence).value(tree.body)
        if isinstance(value, _Marker):
            return value.point if value.present else None
        if value is None or isinstance(value, tuple):
            return value
        raise ExpressionError("The reference must be a marker or mean(...).")
    return reference


# --------------------------------------------------------------------------- lecture
_ALLOWED = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.Compare,
            ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq, ast.BinOp, ast.Add, ast.Sub, ast.Mult,
            ast.Div, ast.Name, ast.Load, ast.Attribute, ast.Call, ast.keyword, ast.Constant)


def checkSyntax(text: str, markers: list[str] | None) -> None:
    """Lève ExpressionError si le texte est invalide (markers=None : noms non vérifiés)."""
    if text.strip():
        _parse(text, markers)


def _parse(text: str, markers: list[str] | None) -> ast.Expression:
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except SyntaxError as error:
        raise ExpressionError(f"Syntax error ({error.msg}).") from None
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise ExpressionError(f"Not allowed here: {type(node).__name__}.")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                raise ExpressionError(f"Unknown function. Available: {', '.join(FUNCTIONS)}.")
            if any(k.arg != "p" for k in node.keywords):
                raise ExpressionError("Only the keyword p= is allowed (in count).")
        if isinstance(node, ast.Attribute) and node.attr not in ATTRIBUTES:
            raise ExpressionError(f"Unknown attribute .{node.attr} (use .p, .x or .y).")
        if isinstance(node, ast.Name) and markers is not None and node.id not in FUNCTIONS \
                and node.id not in markers and node.id not in ("True", "False"):
            raise ExpressionError(f"Unknown marker '{node.id}'. Markers: {', '.join(markers) or 'none'}.")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float, bool)):
            raise ExpressionError("Only numbers are allowed as constants.")
    return tree


# --------------------------------------------------------------------------- évaluation
class _Marker:
    def __init__(self, name, xyp, minConfidence):
        self.name = name
        self.x, self.y, self.p = xyp if xyp is not None else (0.0, 0.0, 0.0)
        self.present = self.p >= minConfidence
        self.point = (self.x, self.y)


class _Evaluator:
    def __init__(self, pose: dict, minConfidence: float):
        self.pose, self.minConfidence = pose, minConfidence

    def value(self, node, asBool=False):
        v = self._eval(node)
        if asBool and isinstance(v, _Marker):
            return v.present
        return v

    def _eval(self, node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in ("True", "False"):
                return node.id == "True"
            return _Marker(node.id, self.pose.get(node.id), self.minConfidence)
        if isinstance(node, ast.Attribute):
            return getattr(self._eval(node.value), node.attr)
        if isinstance(node, ast.BoolOp):
            values = [self.value(v, asBool=True) for v in node.values]
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.UnaryOp):
            operand = self.value(node.operand, asBool=isinstance(node.op, ast.Not))
            return (not operand) if isinstance(node.op, ast.Not) else -operand
        if isinstance(node, ast.BinOp):
            a, b = self._number(node.left), self._number(node.right)
            ops = {ast.Add: a + b, ast.Sub: a - b, ast.Mult: a * b}
            if isinstance(node.op, ast.Div):
                return a / b if b else float("inf")
            return ops[type(node.op)]
        if isinstance(node, ast.Compare):
            left = self._number(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                right = self._number(comparator)
                ok = {ast.Lt: left < right, ast.LtE: left <= right, ast.Gt: left > right,
                      ast.GtE: left >= right, ast.Eq: left == right, ast.NotEq: left != right}[type(op)]
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.Call):
            return self._call(node)
        raise ExpressionError(f"Cannot evaluate {type(node).__name__}.")

    def _number(self, node):
        v = self._eval(node)
        if isinstance(v, _Marker):
            raise ExpressionError(f"'{v.name}' is a marker: use {v.name}.p, .x or .y in a comparison.")
        return v

    def _call(self, node):
        name = node.func.id
        if name == "xor":
            return sum(bool(self.value(a, asBool=True)) for a in node.args) % 2 == 1
        markers = [self._eval(a) for a in node.args]
        if not all(isinstance(m, _Marker) for m in markers):
            raise ExpressionError(f"{name}() takes marker names.")
        if name == "count":
            threshold = self.minConfidence
            if node.keywords:
                threshold = self._number(node.keywords[0].value)
            return sum(m.p >= threshold for m in markers)
        present = [m for m in markers if m.present]                     # mean
        if not present:
            return None
        weight = sum(m.p for m in present)
        return (sum(m.x * m.p for m in present) / weight, sum(m.y * m.p for m in present) / weight)
