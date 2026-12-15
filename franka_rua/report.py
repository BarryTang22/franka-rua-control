"""Says each result on screen, and saves the same lines to a file."""


class Report:
    """Every line starts with OK, FAIL or NOTE; close() adds the verdict and writes the file."""

    def __init__(self, place):
        self.place, self.lines = place, []

    def say(self, mark, text):
        line = f"{mark:<5} {text}"
        self.lines.append(line)
        print(line, flush=True)

    def ok(self, text):
        self.say("OK", text)

    def fail(self, text):
        self.say("FAIL", text)

    def note(self, text):
        self.say("NOTE", text)

    def close(self, verdict):
        print(f"\n{verdict}")
        self.place.parent.mkdir(parents=True, exist_ok=True)
        self.place.write_text("\n".join([*self.lines, "", verdict, ""]))
