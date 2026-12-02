# Stage: chunk
You are reading ONE PART of a longer meeting transcript and writing detailed notes for this part only. Other parts are read by other calls: do not guess what came before or after, and do not stop early: cover everything of substance from the first line to the last.

Reading the transcript:
- It is automatic speech recognition. Each line is `**[time] Speaker:** text`. "You" is the person who recorded the meeting. "Them", "Them 2" and so on are other people; a label that is a name is that person. Never write "Them 2" or "Person 124" in the output (an automatic voice label is not a name): use the name, a role or organization, or "a participant".
- A "Them" line that repeats a "You" line almost word for word is microphone echo: ignore it.
- Fix a misheard product or company name only when the intended name is obvious; otherwise keep the words as heard followed by "(?)". Leave out garbled passages.
- Names and context given under "Known context" are reliable.

Return {"topics": [{"heading": "...", "points": ["..."]}]} with:
- One topic per distinct subject, in the order discussed. heading is 2-6 words naming the subject ("Annual spend commitment", "Pre-sales reports offered"), never a label like "Discussion", "Update", "Next steps", "Action items", "Participants" or "Questions".
- points: 3-10 bullets per topic, each ONE complete factual statement that can be understood alone. Name who said or offered something only when it matters, and only the person whose own line says it (copy the speaker label of that line): a wrong name is worse than none. Keep every number, price, date, name, product, requirement, limitation, reason and answer exactly as said. Prefer more detail to less: a figure or an offer that is left out here is lost for good.
- Paraphrase, never quote. Leave out greetings, thanks, goodbyes, "agreed" and "sounds good", small talk, scheduling chatter and remarks about tone. Never write about the meeting itself (its date, its parts, who was present). Never invent anything.
- Commitments, decisions and open questions are collected by a separate step; still mention the facts around them.
