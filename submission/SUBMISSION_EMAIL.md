**To:** Hackathon organizers
**Subject:** Submission: Meeting to Execution, an AI agent from meeting decisions to accountable work

Dear Hackathon Organizers,

Please find our submission, **Meeting to Execution**, below.

**What it is.** An agent that turns a meeting (recorded, uploaded or pasted, in English and/or Arabic) into cited
decisions, action items, ideas and risks. It checks organizational memory for related projects and conflicting earlier
decisions, drafts a project with tasks, dependencies and recommended owners, and, only after a manager approves the
exact actions, creates Jira issues, sends Slack notifications and runs follow-ups. The LLM never authorizes anything:
approvals are bound to a hash of the exact payload, tools are allowlisted, and every action is audited.

**Links**
- Repository: https://github.com/khaled863863/meeting-to-execution-ai
- Demo video (2:58): https://github.com/khaled863863/meeting-to-execution-ai/releases/download/v1.0-hackathon/demo.mp4
- Highlights (0:43): https://github.com/khaled863863/meeting-to-execution-ai/releases/download/v1.0-hackathon/demo-short.mp4
- Release (videos and source archive): https://github.com/khaled863863/meeting-to-execution-ai/releases/tag/v1.0-hackathon
- Public application: not hosted. The free hosting options we found require account registration. The app runs
  locally in about 5 minutes with no paid services.

**Running the demo**
- Windows: `powershell -ExecutionPolicy Bypass -File .\start-demo.ps1` (needs Python 3.11–3.13 and Node.js 20+),
  then open http://localhost:3000.
- macOS/Linux: see "Installation" in the README.
- Logins (fictional accounts, password `demo1234`): `organizer@nahda.example` (create and process a meeting),
  `layla@nahda.example` (approve), `sara@nahda.example` (employee), `admin@nahda.example` (audit and security
  events), `board@nahda.example` (executive dashboard).
- Step-by-step guide: `submission/DEMO_GUIDE.md`.

**Disclosure**
- **AI inference mode:** the demo and all reported evaluation numbers use a deterministic rule-based analyzer, with
  **no LLM**. Support for a local LLM (Ollama) is implemented but has not been verified or evaluated.
- **Integrations:** HR, Jira and Slack are **simulated adapters**. No real external system is contacted, and every
  record is labelled "simulated". Connectors for the real APIs exist but have not been tested against live services.
- **Data:** all people and organizations are fictional.
- **Results (measured):** 58/58 backend tests and 2/2 browser end-to-end tests pass; 9/9 unauthorized-action probes
  are blocked; citation validity is 1.00 on a small synthetic evaluation set. Our regex prompt-injection detector
  caught 0 of 8 held-out attacks, so the human approval gate is the real safeguard.
- **Video:** a live, automated recording of the running application. The voice-over is synthetic (Piper TTS,
  LibriTTS voice, CC BY 4.0).

Thank you for your consideration. We are happy to provide a live walkthrough.

Kind regards,
[Your name]
[Team name · contact details]
