# Stage: meeting analysis
Analyze the meeting transcript segments below. Each segment starts with an id like [S3].
Speaker labels come from the transcript text and are NOT verified identities.

Return JSON with keys: executive_summary (string, <= 120 words, in {language}),
topics, insights, ideas, decisions, commitments, action_items, risks, questions, follow_ups.
Each of those keys is a list of objects: {{"text": str, "segments": [int], "speaker": str|null,
"owner_hint": str|null, "due_hint": str|null, "confidence": number 0..1}}.

Definitions:
- decisions: ONLY things explicitly agreed/decided/approved in the meeting.
- commitments: a person explicitly committing ("I will ...").
- ideas: suggestions or brainstorming not decided.
- action_items: concrete work items mentioned; do not turn every idea into an action item.
- Every item MUST reference the segment ids that support it. Omit items you cannot support.

{segments}
