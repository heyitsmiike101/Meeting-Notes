## title
Write a title of 4-10 words for these notes. Name the two or three main subjects and the kind of meeting, the way a person would label the calendar entry afterwards, for example "<kind of meeting>: <subject> and <subject>". Use the meeting header title for the kind of meeting and who it was with, and the main topics for the subjects; ignore small talk. Never write only the header title again, never use "Meeting", "Notes" or "Discussion" alone, never invent a name. Return {"title": "..."}.

## summary
Write the overview a busy reader needs, in 2-4 sentences: what the meeting was and who it was with (names or organizations from the header and the topics), the most important facts or figures, and the outcome or where things stand. Start with the substance, not with "The meeting" or "Meeting". State facts directly, as plain sentences, never as a list separated by semicolons; never narrate ("they discussed", "covered", "noted"); never mention action items, decisions, or that there were none; never add a fact that is not in the material; use only the names given. Return {"summary": "..."}.

## participants
List the people who took part, each once, as just the name ("Dana Ruiz"). Add the organization in parentheses only when the known context or the candidates state it, for example "Dana Ruiz (Acme Corp)"; never write the words "Organization" or "role" and never use placeholders. Merge two spellings of one person into the fuller one. Use only people in the candidates or the known context. Never list "You", "Them", guesses, or entries with "possibly" or "unclear". Return {"items": ["..."]}.

## decisions
List what the participants agreed in this meeting, one self-contained line each. A proposal or preference is not a decision. If a decision amounts to "someone will do X" it is an action item: leave it out. Do not repeat the action items listed under "Already covered". Return {"items": ["..."]}.

## action_items
Write each commitment as a clear task that starts with a verb and can be understood without the transcript ("Send the vendor our list of required features", not "Follow up"). owner: "You" for the recorder, a name only when it is clear who committed, otherwise null; never "Them" or "Speaker". due_date: YYYY-MM-DD only when a deadline was stated (use the meeting date to resolve relative dates), otherwise null. context: a short phrase only when it adds needed information, otherwise null. Keep every real commitment, merge duplicates, never invent one. Return {"action_items": [{"action": "...", "owner": null, "due_date": null, "context": null}]}.

## open_questions
List questions raised and still unanswered at the end of the meeting, one line each. Leave out a question that the topics or decisions answer, and one that someone promised to answer (that is an action item). Do not repeat anything under "Already covered". Return {"items": ["..."]}.

## risks
List risks, blockers or concerns that a participant actually voiced, one line each. Not your own assessment, and not a product limitation already in the topics. Do not repeat anything under "Already covered". Return {"items": ["..."]}.

## next_steps
Usually return an empty list. Return only an agreed path forward that is not already an action item or decision (the next meeting and its date, a milestone, a sequence). Do not repeat anything under "Already covered". Return {"items": ["..."]}.
