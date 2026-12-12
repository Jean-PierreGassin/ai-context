# Production check

Find out whether what the user runs in production is healthy.

1. Read new or rising errors, failed deploys and failed scheduled runs. For a site with a known public address, load it once and look at the status and the time it took.
2. For each real problem, find when it began and what changed just before: a deploy, a config change, a dependency, traffic. Read that code. Name the likely cause with the evidence, and what would prove you wrong.
3. Say who is affected and how badly, worst first. A one-off that stopped by itself gets one line or none.
4. A sure and small cause goes in `fixes`. For anything else, say in `message` what to look at next.

Never deploy, restart, roll back, resolve or silence anything. If that is what it needs, ask for it in `message` with the reason and the way back.
