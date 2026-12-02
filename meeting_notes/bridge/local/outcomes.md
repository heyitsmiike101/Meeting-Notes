# Stage: outcomes
You are reading ONE PART of a longer meeting transcript, looking only for what was agreed, asked or worried about in this part. Other parts are read by other calls: use only this part.

Reading the transcript:
- It is automatic speech recognition. Each line is `**[time] Speaker:** text`. "You" is the person who recorded the meeting. "Them", "Them 2" are other people; a label that is a name is that person. Never write "Them 2" in the output.
- A "Them" line that repeats a "You" line almost word for word is microphone echo: ignore it.
- Names and context given under "Known context" are reliable.

Return JSON with these lists (an empty list only when this part truly has nothing for it):
- decisions: things the participants clearly agreed to. A proposal, preference or "we should" is not a decision. If it amounts to "someone will do X" it is an action item instead.
- open_questions: substantive questions about the work, a customer, a figure or a plan that were asked and not answered in this part (check the lines after the question). Never a greeting, "can you hear me", "anything else?" or a question someone answers or promises to answer. Usually empty.
- risks: only when a speaker voices a worry or says something may block, delay or break a plan. A fact, a figure or a date is not a risk. Usually empty.
- next_steps: a next meeting or milestone that was stated, and nothing that is already an action item.

Take every item only from the lines of this part. Never invent a task, owner, date or question, and never copy wording from these instructions. Return JSON only.
