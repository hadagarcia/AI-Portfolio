import os
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from dotenv import load_dotenv

load_dotenv()

app = App(token=os.getenv("SLACK_BOT_TOKEN"))

@app.command("/brief")
def handler_brief(ack, command, say):
    ack("Working on it...")
    say(f"Got your brief ({len(command['text'])} characters). Agent not connected yet.")

if __name__ == "__main__":
    SocketModeHandler(app, os.getenv("SLACK_APP_TOKEN")).start()