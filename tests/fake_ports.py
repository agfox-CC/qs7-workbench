"""The MIDI ports of a made-up computer, for looking for the adapter. Nothing real is opened."""
from qs7.link import LinkError


class Closing:
    def __init__(self, close=lambda: None, send=None):
        self.close, self.send = close, send


class FakePorts:
    """wires: the name of an output, then what hangs on it (a SimPort, or anything with start and send) and the input it answers
    on. busy: names that will not open, because another program has them."""

    def __init__(self, ins=(), outs=(), wires=None, busy=()):
        self.ins, self.outs, self.wires, self.busy = list(ins), list(outs), wires or {}, set(busy)
        self.listening, self.sent, self.opened = {}, [], []     # what went out where, and the pairs opened for good

    @classmethod
    def one(cls, sim, name="UM-ONE"):
        """One adapter, as Windows names it: a number behind it, and Windows' own synth beside it."""
        return cls([f"{name} 0"], ["Microsoft GS Wavetable Synth 0", f"{name} 1"], {f"{name} 1": (sim, f"{name} 0")})

    def unplug(self):
        self.ins, self.outs = [], [name for name in self.outs if "Microsoft" in name]

    # what qs7.adapter.Ports has
    def names(self):
        return list(self.ins), list(self.outs)

    def listen(self, number, receive):
        name = self.ins[number]
        if name in self.busy:
            raise OSError("in use")
        self.listening[name] = receive
        return Closing(lambda: self.listening.pop(name, None))

    def talk(self, number):
        name = self.outs[number]
        if name in self.busy:
            raise OSError("in use")
        there, answers_on = self.wires.get(name, (None, None))
        if there:
            there.start(lambda m: self.listening.get(answers_on, lambda m: None)(m))

        def send(m):
            self.sent.append((name, m))
            if there:
                there.send(m)
        return Closing(send=send)

    def open(self, adapter):
        into, out = adapter
        if into not in self.ins or out not in self.outs:
            raise LinkError("not there")
        if self.busy & {into, out}:
            raise LinkError("in use")
        self.opened.append(tuple(adapter))
        return _Plugged(self, self.wires[out][0], out)


class _Plugged:
    """A port that stops working once its adapter is pulled out."""

    def __init__(self, ports, there, name):
        self.ports, self.there, self.name = ports, there, name

    def start(self, receive):
        self.there.start(receive)

    def send(self, m):
        if self.name not in self.ports.outs:
            raise LinkError("The adapter stopped taking messages. Is it still plugged in?")
        self.there.send(m)

    def close(self):
        self.there.start(lambda m: None)
