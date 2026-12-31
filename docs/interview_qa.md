# Interview Q&A

### 1. Why use rules, not the LLM, to detect violations?
These six checks are exact: arithmetic, dates, formats, duplicates. Code gives
the same answer every time, costs nothing per row, and can be unit tested and
audited. An LLM could miss a row or invent one. I use it for wording only.

### 2. Then what is the LLM for?
Turning a violation record into a short explanation and a suggested fix. Honest
answer: for six fixed rules, templates do much of this. The LLM path is there to
test whether it adds value, and I have not measured that yet.

### 3. Why validate the output against a schema?
Model output is untrusted text. A strict Pydantic model rejects wrong types,
extra fields (such as a sneaked-in verdict), an empty explanation and a
confidence outside 0 to 1. I also check that the record and rule IDs match the
violation sent. In the app an invalid reply is retried once, then replaced by a
template. It validates shape, not truth: a well-formed explanation can still be
wrong.

### 4. How does the eval work?
Two parts. Rules: compare (record, rule) pairs found with the ground truth and
compute precision, recall and F1. Explanations: run prompts v1 and v2 on the
same 20 cases, check schema validity, IDs, required values and that a fix is
present, then have an LLM judge score accuracy, clarity and actionability. A
drop of more than 2 points in v2 is flagged. Replies are cached.

### 5. What does 1.000 F1 really mean?
That the code matches the spec on synthetic data: 61 of 61 violations. I wrote
both the generator and the rules, so it is not evidence of real-world accuracy.
To measure that I would need real orders labelled by someone else.

### 6. What are the live eval results?
Complete on one pinned model, nvidia/nemotron-3.5-super-vl:free via
OpenRouter: v1 and v2 both 20/20, 100% on schema validity, record and rule
IDs, must_mention and fix present, zero fallbacks, judge 5.00/5 for both,
latency about 5.6s vs 6.5s. I do not claim the prompts are equally good:
perfect scores mean my 20 clean cases could not separate them, and the judge
is the same model that wrote the explanations, unchecked against human
grades. Two earlier free models stopped on HTTP 429 from shared upstream
pools before I switched.

### 7. How do you handle rate limits?
A 429 stops further calls at once. The app falls back to templates, and the eval
saves every reply so a rerun continues where it stopped. To stay within free
limits, the app explains at most 10 violations per run and the eval waits 10
seconds between calls. There is no automatic backoff yet.

### 8. What about PII and data privacy?
All data here is synthetic. In mock mode nothing leaves the machine. In live
modes, violation details go to the provider, including values such as GSTIN and
amounts, and the app says so on screen. With real data I would get approval for
the provider, check its retention policy and mask fields the model does not
need. The run log stores a hash of the file, not its contents.

### 9. What about prompt injection from an uploaded file?
A cell could contain instructions. The v2 prompt says to treat values as data,
but a prompt is not a guarantee. The stronger protection is structural: the
model cannot change the pass/fail result and has no tools. It could still write
a misleading explanation, so the evidence is shown beside it.

### 10. What would you do next?
Write harder eval cases that separate the prompts, test against the real Anthropic API,
test the rules on independently labelled data, and check the judge against human
grades.
