import ast
import operator
import re

OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos
}

class MathEvaluator:
    def _safe_eval_node(self, node):
        if isinstance(node, ast.Expression):
            return self._safe_eval_node(node.body)
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)):
                return node.value
            raise TypeError('Non-numeric constant')
        elif isinstance(node, ast.BinOp):
            left = self._safe_eval_node(node.left)
            right = self._safe_eval_node(node.right)
            op_type = type(node.op)
            if op_type in OPERATORS:
                if op_type == ast.Div and right == 0:
                    raise ZeroDivisionError('Division by zero')
                if op_type == ast.Pow:
                    if right > 1000 or (abs(left) > 100000 and right > 10):
                        raise OverflowError('Exponent value is too large')
                return OPERATORS[op_type](left, right)
            raise TypeError(f'Unsupported operator: {op_type}')
        elif isinstance(node, ast.UnaryOp):
            operand = self._safe_eval_node(node.operand)
            op_type = type(node.op)
            if op_type in OPERATORS:
                return OPERATORS[op_type](operand)
            raise TypeError(f'Unsupported unary operator: {op_type}')
        else:
            raise TypeError(f'Unsupported node: {type(node)}')

    def _format_number(self, val):
        if isinstance(val, float):
            if val.is_integer():
                return f'{int(val):,}'
            s = f'{val:,.8f}'.rstrip('0').rstrip('.')
            return s
        return f'{val:,}'

    def evaluate(self, text):
        if not text or not isinstance(text, str):
            return None

        clean = text.strip()
        lower = clean.lower()

        # Non-math question exclusions
        non_math_starters = ['who', 'where', 'when', 'why', 'whose', 'which country', 'what company', 'what brand', 'tell a story', 'tell me about']
        if any(lower.startswith(starter) for starter in non_math_starters):
            return None

        # Strip conversational prefixes
        prefix_patterns = [
            r"^(?:can\s+you\s+)?(?:please\s+)?(?:calculate|compute|solve|evaluate)\s+(?:the\s+(?:following\s+)?)?",
            r"^(?:what\s+is|what\'s|whats)\s+(?:the\s+(?:value\s+of|result\s+of|answer\s+(?:for|to)|calculation\s+of|product\s+of|sum\s+of|difference\s+of)\s+)?",
            r"^(?:how\s+much\s+is)\s+",
            r"^(?:tell\s+me\s+(?:what\s+is|the\s+answer\s+for|the\s+value\s+of)?)\s*",
        ]
        expr_candidate = lower
        for pat in prefix_patterns:
            expr_candidate = re.sub(pat, '', expr_candidate, flags=re.I).strip()

        # Strip conversational suffixes
        suffix_patterns = [
            r"(?:\s*[\?,!]*\s*(?:what\'s\s+the\s+answer|whats\s+the\s+answer|what\s+is\s+the\s+answer|what\s+is\s+it|what\s+is\s+that|equals\s+what|is\s+what|please)[\?,!]*)+$",
            r"[\?!=]+$"
        ]
        for pat in suffix_patterns:
            expr_candidate = re.sub(pat, '', expr_candidate, flags=re.I).strip()

        # Normalize word operators
        expr_candidate = re.sub(r'\b(?:multiplied\s+by|into|times)\b', ' * ', expr_candidate)
        expr_candidate = re.sub(r'\b(?:divided\s+by|over)\b', ' / ', expr_candidate)
        expr_candidate = re.sub(r'\b(?:plus|add|added\s+to)\b', ' + ', expr_candidate)
        expr_candidate = re.sub(r'\b(?:minus|subtracted\s+by)\b', ' - ', expr_candidate)
        expr_candidate = re.sub(r'\b(?:to\s+the\s+power\s+of|raised\s+to\s+the\s+power\s+of|raised\s+to|power\s+of|power)\b', ' ^ ', expr_candidate)

        # Remove commas inside numbers (e.g. 1,250 -> 1250)
        normalized = re.sub(r'(?<=\d),(?=\d)', '', expr_candidate)

        # Normalize mathematical symbols
        normalized = normalized.replace('×', '*').replace('÷', '/').replace('^', '**')
        # Replace letter 'x' or 'X' between numbers or parentheses with '*'
        normalized = re.sub(r'(?<=\d|\))\s*[xX]\s*(?=\d|\()', ' * ', normalized)

        # Validate allowed arithmetic characters strictly
        valid_chars_pattern = r'^[0-9\.\+\-\*/\%\(\)\s]+$'
        if not re.match(valid_chars_pattern, normalized.strip()):
            return None

        # Must have at least one arithmetic operator and at least one digit
        if not re.search(r'[\+\-\*/\%]', normalized):
            return None
        if not re.search(r'\d', normalized):
            return None

        # Safely evaluate using AST
        try:
            parsed = ast.parse(normalized.strip(), mode='eval')
            res_val = self._safe_eval_node(parsed)
        except ZeroDivisionError:
            return 'Cannot divide by zero.'
        except Exception:
            return None

        # Build clean visual display expression
        display_expr = expr_candidate
        display_expr = re.sub(r'(?<=\d),(?=\d)', '', display_expr)
        display_expr = display_expr.replace('*', '×').replace('x', '×').replace('X', '×').replace('/', '÷')

        # Add thousands commas to numbers in the expression
        def comma_fmt(m):
            num = m.group(0)
            try:
                if '.' in num:
                    p = num.split('.')
                    return f'{int(p[0]):,}.{p[1]}'
                return f'{int(num):,}'
            except Exception:
                return num

        display_expr = re.sub(r'\b\d+(?:\.\d+)?\b', comma_fmt, display_expr)
        display_expr = re.sub(r'\s+', ' ', display_expr).strip()

        formatted_res = self._format_number(res_val)
        return f'{display_expr} = {formatted_res}'

math_evaluator = MathEvaluator()
