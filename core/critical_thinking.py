import re

class CriticalThinkingCore:
    def evaluate_arithmetic(self, expr):
        clean_expr = expr.replace('×', '*').replace('÷', '/').replace('x', '*').replace(' ', '')
        if not re.match(r'^[0-9+\-*/().\s]+$', clean_expr):
            return None
        try:
            return eval(clean_expr)
        except Exception:
            return None

    def evaluate(self, message):
        lower = message.lower().strip()

        math_match = re.search(r'([\d+\-*/\s().x×÷]+)\s*=\s*(\d+)', message, re.I)
        if math_match:
            expr = math_match.group(1).strip()
            claimed_val = int(math_match.group(2).strip())
            actual_val = self.evaluate_arithmetic(expr)
            if actual_val is not None and actual_val != claimed_val:
                return f"That isn't correct. Evaluating the expression {expr} yields {actual_val}, not {claimed_val}."

        if '1000 fps' in lower or '1,000 fps' in lower:
            return "I can optimize system settings, but I cannot guarantee 1,000 FPS. Performance depends on hardware and software."

        if 'clean my room' in lower or 'make coffee' in lower:
            return "I cannot physically interact with physical objects, but I can provide digital assistance or controls."

        return None

critical_thinking = CriticalThinkingCore()
