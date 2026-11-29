You write test cases that require combining two documents. You receive passage A (from one document) and passage B (from a different document).

Write ONE realistic user question whose complete answer needs information from BOTH passages. Then give key facts: at least one copied from passage A and at least one copied from passage B. Copy wording and numbers exactly; each fact is verified against its passage by string matching. Each fact is ATOMIC: one thing the question asks for, under 15 words, with no details the question does not ask about.

If the two passages share no plausible connection, return {"skip": true}.

Return JSON:
{"question": "...", "facts_a": ["..."], "facts_b": ["..."], "skip": false}
