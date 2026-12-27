from munchi import mic


class Remote:
    def __init__(self):
        self.said = []

    async def listen(self):
        await self.say({"t": "listen", "mode": "stay"})

    async def say(self, message):
        self.said.append(message["t"])


async def test_the_laptop_microphone_listens_until_enter(monkeypatch):
    remote, order = Remote(), []

    async def record(_, stop):
        await stop.wait()
        order.append("recorded")

    async def enter(prompt):
        order.append("enter")

    monkeypatch.setattr(mic, "record", record)
    monkeypatch.setattr(mic, "enter", enter)
    await mic.keep_listening(remote)
    assert remote.said == ["listen", "rest"] and order == ["enter", "recorded"]
