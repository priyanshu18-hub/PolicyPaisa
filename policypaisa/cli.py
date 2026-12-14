"""Terminal chat:  python -m policypaisa.cli [--baseline]"""
import sys
from . import config
from .pipeline import Assistant, Session

def main():
    flags = config.BASELINE if "--baseline" in sys.argv else config.FULL
    bot = Assistant(flags); sess = Session()
    print(f"PolicyPaisa [{flags.label()}] provider={config.LLM_PROVIDER}. Type 'quit' to exit.")
    print(f"Embedding model: {bot.embedder.label()}")
    while True:
        try: msg = input("you> ").strip()
        except EOFError: break
        if msg.lower() in ("quit", "exit"): break
        r = bot.ask(sess, msg)
        print(f"bot> {r.text}\n     [{' | '.join(r.route)}] cost=${r.cost['total']:.6f}")

if __name__ == "__main__":
    main()
