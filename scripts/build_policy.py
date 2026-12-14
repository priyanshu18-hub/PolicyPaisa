"""Write data/policy_v1.md and data/policy_v2.md from policypaisa/policy_data.py"""
import sys; sys.path.insert(0, ".")
from policypaisa import config
from policypaisa.policy_data import POLICY, render_markdown
for v in POLICY:
    (config.DATA / f"policy_{v}.md").write_text(render_markdown(v), encoding="utf-8"); print("wrote", f"policy_{v}.md")
