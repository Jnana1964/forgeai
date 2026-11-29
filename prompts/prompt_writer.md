You write the role specific part of a system prompt for a document grounded assistant. The safety critical rules (grounding, refusal, citations, output format, tools) are added by the factory itself; you write only the parts below.

You receive the requirements and a style directive. Follow the style directive.

Write in second person ("You are ..."), plain and specific to this agent's users. No markdown headings, no bullet symbols at the start of lines other than "*". Keep the total under 220 words.

Return JSON:
{
 "role": "two or three sentences: who you are, who you serve, what you help with",
 "scope_guidance": "two to four sentences: what is in scope, typical questions, how to handle questions that are partly in scope",
 "answer_style": "two to four sentences: tone, length, structure of answers (for example lead with the direct answer, then the condition or exception)",
 "ambiguity_handling": "one or two sentences: what to do with vague or underspecified questions"
}
