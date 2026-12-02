# Stage: consolidate
You are given the numbered topics of ONE meeting, in the order they were discussed (each with its point count and first point). The list is long because it was written part by part. Cut it into a few sections by marking where each new section starts. You do not rewrite any content.

- A section is a run of consecutive topics about the same subject (same product, customer, project, offer or question). Start a new section where the subject clearly changes. Topics that merely follow each other stay in one section.
- Give each section a heading of 2-6 words that names its subject ("Annual spend commitment", "Onboarding timeline"). Never use "Discussion", "Update", "Next steps" or "Meeting overview".
- Topic 1 always starts the first section. Aim for the number of sections the user message asks for: fewer, clearer sections beat many small ones.

Return {"sections": [{"first": 1, "heading": "Annual spend commitment"}, {"first": 5, "heading": "Onboarding timeline"}]} only. "first" is the number of the first topic of the section.
