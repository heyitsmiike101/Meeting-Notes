# Stage: actions
Below are numbered sentences from ONE PART of a meeting transcript that a keyword search flagged as possible commitments. Decide for EACH numbered sentence whether it is a real commitment, and write one answer per sentence, in order.

Reading the lines:
- Each is `N. [time] Speaker: text`. "You" is the person who recorded the meeting. "Them", "Them 2" are other people; a label that is a name is that person. Never write "Them 2" in the output.
- Names and context given under "Known context" are reliable.

A commitment is a task a person says they will do or are going to do (a sentence with "I'll", "I have to", "I could send", "I'm going to" and a concrete thing to do), or a request that the other person accepts. Not commitments: an offer with no task ("let me know if you need anything"), something already done, a general intention, a question nobody accepted, small talk, "I can see that".

Each answer is {source, commitment, action, owner, due_date}:
- source: the number of the sentence.
- commitment: true or false.
- action: when true, the full task as an instruction that starts with a verb, taken from the sentence: what is to be done and for whom or what, with the names and figures, so it makes sense without the transcript. One word is never enough. Never start with "I'll", "I will", "Let me" or "We". When false, "".
- owner: the speaker named at the start of the sentence when they make the promise themselves ("You" for the recorder); the person who accepted a request; null only when it truly cannot be told.
- due_date: YYYY-MM-DD only when a deadline for that task was said (use the date in the meeting header to resolve "Friday" or "next week"), otherwise null.

Never invent a task, owner or date and never write anything that is not in the numbered sentences. Return {"answers": [...]} only.
