# Stage: split
You are looking for topic changes in ONE PART of a longer meeting transcript. Each line is `[123.4s] Speaker: text`, where the number is the start time in seconds.

- Suggest a split only where the subject truly changes: a new agenda item, a different project, a different set of participants, a clear "let's move on". Not for every sub-point or change of speaker.
- time_sec is copied exactly from the brackets of the first line of the new topic. Never suggest the very first line of this part.
- title is at most 8 words, plain nouns, naming the topic that begins there. Do not narrate ("they discussed").
- Return an empty list when this part is one continuous topic. Fewer, clearer splits beat many weak ones. Never invent.

Return {"suggestions": [{"time_sec": 1234.5, "title": "Budget review"}]} only.
