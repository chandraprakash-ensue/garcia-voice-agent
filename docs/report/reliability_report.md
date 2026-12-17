# Calling reliability report (Markdown mirror)

Generated 2026-11-24 12:50 UTC. Branch `calling-reliability-t2`. Commit `af637fafe9a2`.
scenarios.jsonl sha256 `0556a0fa3c9ea65859ba4502b05927160f1831ddb210fb1c89ee78c40d0e0ac5`.

**Status:** Offline simulation only. No real phone calls yet.

## KPI (source: data.json)
- Scenarios MATCH (PRE-FIX): **27/50 PRE-FIX** (triage check: OK)
- False AI connections: **0** / 150 runs (064811Z)
- Defects fixed: **5 / 5** (hold-06, dev-22, dev-31, lm-02, connect-negation-guard)
- Fixtures: **21/21** | Unit suites: **15/15**

## Triage counts (50 scenarios, agreed classes)
- DISPUTED: 3
- INVALID_SCENARIO: 13
- LABEL_ONLY: 4
- MATCH: 27
- REAL_DEFECT: 3

Matcher pass vs summary: 27/50 scorer pass (064811Z `scenarios_passed_n`).

## Latency (intent model API calls only)
n=36 p50=315.0 ms p95=800.0 max=800 timeouts=3 @ 800 ms.
Harness wall n=222 explained in dashboard technical tab.

## Explorer
See `reliability_report.html` or `test_cases.csv` (106 rows).

## Appendix transcripts
<details><summary>50 × run1 (064811Z)</summary>

<details><summary>dev-01</summary><pre>### dev-01

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;no thanks&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-02</summary><pre>### dev-02

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=greet caller=&quot;I&#x27;m good&quot; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;llm&#x27; gate_action=&#x27;llm_override&#x27;</pre></details>
<details><summary>dev-03</summary><pre>### dev-03

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=greet caller=&#x27;not for me&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;rules_unclear&#x27;</pre></details>
<details><summary>dev-04</summary><pre>### dev-04

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;no thank you&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-05</summary><pre>### dev-05

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;stop calling&#x27; rule_label=&#x27;DND&#x27; intent_llm=&#x27;DND&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **dnd**: Understood. We won&#x27;t call this number again. Sorry for the disturbance. Goodbye.</pre></details>
<details><summary>dev-06</summary><pre>### dev-06

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&quot;don&#x27;t call again&quot; rule_label=&#x27;DND&#x27; intent_llm=&#x27;DND&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **dnd**: Understood. We won&#x27;t call this number again. Sorry for the disturbance. Goodbye.</pre></details>
<details><summary>dev-07</summary><pre>### dev-07

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;hello?&#x27; rule_label=&#x27;HEAR_CHECK&#x27; intent_llm=&#x27;HEAR_CHECK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hear_you**: Yes, I can hear you. Go ahead.
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_short**: Would you like me to connect you to the AI assistant now?
- state=offer caller=&#x27;hello?&#x27; rule_label=&#x27;HEAR_CHECK&#x27; intent_llm=&#x27;HEAR_CHECK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hear_2**: Yep, I&#x27;m here, go ahead.
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_short**: Would you like me to connect you to the AI assistant now?
- state=offer caller=&#x27;hello?&#x27; rule_label=&#x27;HEAR_CHECK&#x27; intent_llm=&#x27;HEAR_CHECK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hear_3**: Hearing you fine.
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_short**: Would you like me to connect you to the AI assistant now?
- state=offer caller=&#x27;hello?&#x27; rule_label=&#x27;HEAR_CHECK&#x27; intent_llm=&#x27;HEAR_CHECK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-08</summary><pre>### dev-08

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;who is this&#x27; rule_label=&#x27;WHO&#x27; intent_llm=&#x27;WHO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **about**: This is Garcia, an AI assistant from Ensue Soft. We&#x27;re an AI engineering company that builds voice agents for business calls. Want to see one in action?
- state=offer caller=&#x27;who is this&#x27; rule_label=&#x27;WHO&#x27; intent_llm=&#x27;WHO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_short**: Would you like me to connect you to the AI assistant now?
- state=offer caller=&#x27;who is this&#x27; rule_label=&#x27;WHO&#x27; intent_llm=&#x27;WHO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_alt**: No pressure. Would you rather I connect you for a two minute demo, or send you the details instead?
- state=offer caller=&#x27;who is this&#x27; rule_label=&#x27;WHO&#x27; intent_llm=&#x27;WHO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_final**: Last one from me. Shall I connect you now, or would a callback later suit you better?</pre></details>
<details><summary>dev-09</summary><pre>### dev-09

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=offer caller=&#x27;what&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;rules_unclear&#x27;</pre></details>
<details><summary>dev-10</summary><pre>### dev-10

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;wait&#x27; rule_label=&#x27;HOLD&#x27; intent_llm=&#x27;HOLD&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **one_moment**: One moment please.
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=greet caller=&#x27;hold on&#x27; rule_label=&#x27;HOLD&#x27; intent_llm=&#x27;HOLD&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hold_2**: Sure, take your time. I&#x27;m right here.
- state=greet caller=&#x27;not interested&#x27; rule_label=&#x27;NOT_INTERESTED&#x27; intent_llm=&#x27;NOT_INTERESTED&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-11</summary><pre>### dev-11

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;yes&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hook**: Thanks. Quick heads up, I&#x27;m an AI voice assistant. We build voice agents for businesses, and this call is a live demo. Is that okay?
- state=hook caller=&#x27;hello?&#x27; rule_label=&#x27;HEAR_CHECK&#x27; intent_llm=&#x27;HEAR_CHECK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hear_you**: Yes, I can hear you. Go ahead.
- state=hook caller=&#x27;yeah go&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **pitch_value**: Our agents answer calls around the clock, follow up with new leads within seconds, and book appointments. So your team only speaks to people who are ready to talk.
  - clip **pitch_demo**: And since you&#x27;re already talking to one, you can judge the quality yourself. It takes about two minutes, with no commitment.
  - clip **offer**: I can connect you with our AI assistant, who can show how this would work for your business. Shall I connect you?
- state=offer caller=&#x27;hmm&#x27; rule_label=&#x27;YES_WEAK&#x27; intent_llm=&#x27;YES_WEAK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_short**: Would you like me to connect you to the AI assistant now?</pre></details>
<details><summary>dev-12</summary><pre>### dev-12

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;take me off your list&#x27; rule_label=&#x27;DND&#x27; intent_llm=&#x27;DND&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **dnd**: Understood. We won&#x27;t call this number again. Sorry for the disturbance. Goodbye.</pre></details>
<details><summary>dev-13</summary><pre>### dev-13

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;do not call me again&#x27; rule_label=&#x27;DND&#x27; intent_llm=&#x27;DND&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **dnd**: Understood. We won&#x27;t call this number again. Sorry for the disturbance. Goodbye.</pre></details>
<details><summary>dev-14</summary><pre>### dev-14

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;okay okay bye&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-15</summary><pre>### dev-15

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;hmm&#x27; rule_label=&#x27;YES_WEAK&#x27; intent_llm=&#x27;YES_WEAK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_short**: Would you like me to connect you to the AI assistant now?
- state=offer caller=&#x27;yeah&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **confirm_connect**: Shall I connect you to our assistant now? Just say yes if you would like that.
- state=offer caller=&#x27;bye&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-16</summary><pre>### dev-16

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;yes&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hook**: Thanks. Quick heads up, I&#x27;m an AI voice assistant. We build voice agents for businesses, and this call is a live demo. Is that okay?
- state=hook caller=&#x27;yes&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **pitch_value**: Our agents answer calls around the clock, follow up with new leads within seconds, and book appointments. So your team only speaks to people who are ready to talk.
  - clip **pitch_demo**: And since you&#x27;re already talking to one, you can judge the quality yourself. It takes about two minutes, with no commitment.
  - clip **offer**: I can connect you with our AI assistant, who can show how this would work for your business. Shall I connect you?
- state=offer caller=&#x27;yes connect me&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **connecting**: Great. Connecting you to our AI assistant now. One moment.</pre></details>
<details><summary>dev-17</summary><pre>### dev-17

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;okay&#x27; rule_label=&#x27;YES_WEAK&#x27; intent_llm=&#x27;YES_WEAK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **confirm_connect**: Shall I connect you to our assistant now? Just say yes if you would like that.
- state=offer caller=&#x27;go ahead&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **connecting**: Great. Connecting you to our AI assistant now. One moment.</pre></details>
<details><summary>dev-18</summary><pre>### dev-18

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;who are you&#x27; rule_label=&#x27;WHO&#x27; intent_llm=&#x27;WHO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **about**: This is Garcia, an AI assistant from Ensue Soft. We&#x27;re an AI engineering company that builds voice agents for business calls. Want to see one in action?
- state=offer caller=&#x27;what does this do&#x27; rule_label=&#x27;WHAT_DOES_IT_DO&#x27; intent_llm=&#x27;WHAT_DOES_IT_DO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **what_does_it_do**: In short, it picks up calls, answers questions, qualifies leads, and books appointments, in English and Hindi, any time of day. Would you like to try it?
- state=offer caller=&#x27;not now bye&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-19</summary><pre>### dev-19

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;how much does it cost&#x27; rule_label=&#x27;PRICE&#x27; intent_llm=&#x27;PRICE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **price**: Pricing depends on call volume and what you want it to do, so there&#x27;s no single number. Our assistant can give you a quick estimate. Shall I connect you?
- state=offer caller=&#x27;too expensive bye&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-20</summary><pre>### dev-20

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;are you a robot&#x27; rule_label=&#x27;IS_AI&#x27; intent_llm=&#x27;IS_AI&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **is_this_ai**: Yes, I&#x27;m an AI voice assistant from Ensue Soft. That&#x27;s exactly what we build, so you&#x27;re hearing the product right now. Want to see what the full version can do?
- state=offer caller=&#x27;not interested&#x27; rule_label=&#x27;NOT_INTERESTED&#x27; intent_llm=&#x27;NOT_INTERESTED&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-21</summary><pre>### dev-21

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&quot;I&#x27;m in a meeting&quot; rule_label=&#x27;BUSY&#x27; intent_llm=&#x27;BUSY&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **busy_offer**: No problem at all. I can call you back later, or send a short summary instead. Which works better?
- state=busy caller=&#x27;call me later&#x27; rule_label=&#x27;BUSY&#x27; intent_llm=&#x27;BUSY&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **callback_ok**: Understood. We&#x27;ll call you back at a better time. Thank you.</pre></details>
<details><summary>dev-22</summary><pre>### dev-22

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;busy right now&#x27; rule_label=&#x27;BUSY&#x27; intent_llm=&#x27;BUSY&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **busy_offer**: No problem at all. I can call you back later, or send a short summary instead. Which works better?
- state=busy caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=busy caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=busy caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=busy caller=&#x27;tomorrow afternoon&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;llm&#x27; gate_action=&#x27;llm_override&#x27;</pre></details>
<details><summary>dev-23</summary><pre>### dev-23

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;namaste&#x27; rule_label=&#x27;GREETING&#x27; intent_llm=&#x27;GREETING&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hook**: Thanks. Quick heads up, I&#x27;m an AI voice assistant. We build voice agents for businesses, and this call is a live demo. Is that okay?
- state=hook caller=&#x27;हाँ बोलो&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **pitch_value**: Our agents answer calls around the clock, follow up with new leads within seconds, and book appointments. So your team only speaks to people who are ready to talk.
  - clip **pitch_demo**: And since you&#x27;re already talking to one, you can judge the quality yourself. It takes about two minutes, with no commitment.
  - clip **offer**: I can connect you with our AI assistant, who can show how this would work for your business. Shall I connect you?
- state=offer caller=&#x27;nahi chahiye&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-24</summary><pre>### dev-24

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;kitna paisa&#x27; rule_label=&#x27;PRICE&#x27; intent_llm=&#x27;PRICE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **price**: Pricing depends on call volume and what you want it to do, so there&#x27;s no single number. Our assistant can give you a quick estimate. Shall I connect you?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=offer caller=&#x27;no thanks&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-25</summary><pre>### dev-25

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.</pre></details>
<details><summary>dev-26</summary><pre>### dev-26

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?</pre></details>
<details><summary>dev-27</summary><pre>### dev-27

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;yes connect me, thanks&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **connecting**: Great. Connecting you to our AI assistant now. One moment.</pre></details>
<details><summary>dev-28</summary><pre>### dev-28

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;haan karo, bye&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-29</summary><pre>### dev-29

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;who is this&#x27; rule_label=&#x27;WHO&#x27; intent_llm=&#x27;WHO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **about**: This is Garcia, an AI assistant from Ensue Soft. We&#x27;re an AI engineering company that builds voice agents for business calls. Want to see one in action?
- state=offer caller=&#x27;wait&#x27; rule_label=&#x27;HOLD&#x27; intent_llm=&#x27;HOLD&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **one_moment**: One moment please.
- state=offer caller=&#x27;not interested&#x27; rule_label=&#x27;NOT_INTERESTED&#x27; intent_llm=&#x27;NOT_INTERESTED&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-30</summary><pre>### dev-30

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;okay&#x27; rule_label=&#x27;YES_WEAK&#x27; intent_llm=&#x27;YES_WEAK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **confirm_connect**: Shall I connect you to our assistant now? Just say yes if you would like that.
- state=offer caller=&quot;don&#x27;t call me again&quot; rule_label=&#x27;DND&#x27; intent_llm=&#x27;DND&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **dnd**: Understood. We won&#x27;t call this number again. Sorry for the disturbance. Goodbye.</pre></details>
<details><summary>dev-31</summary><pre>### dev-31

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;how much&#x27; rule_label=&#x27;PRICE&#x27; intent_llm=&#x27;PRICE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **price**: Pricing depends on call volume and what you want it to do, so there&#x27;s no single number. Our assistant can give you a quick estimate. Shall I connect you?
- state=offer caller=&#x27;busy call later&#x27; rule_label=&#x27;BUSY&#x27; intent_llm=&#x27;BUSY&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **busy_offer**: No problem at all. I can call you back later, or send a short summary instead. Which works better?</pre></details>
<details><summary>dev-32</summary><pre>### dev-32

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=greet caller=&#x27;who&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;llm&#x27; gate_action=&#x27;llm_override&#x27;</pre></details>
<details><summary>dev-33</summary><pre>### dev-33

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;yes&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hook**: Thanks. Quick heads up, I&#x27;m an AI voice assistant. We build voice agents for businesses, and this call is a live demo. Is that okay?
- state=hook caller=&#x27;okay&#x27; rule_label=&#x27;YES_WEAK&#x27; intent_llm=&#x27;YES_WEAK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **pitch_value**: Our agents answer calls around the clock, follow up with new leads within seconds, and book appointments. So your team only speaks to people who are ready to talk.
  - clip **pitch_demo**: And since you&#x27;re already talking to one, you can judge the quality yourself. It takes about two minutes, with no commitment.
  - clip **offer**: I can connect you with our AI assistant, who can show how this would work for your business. Shall I connect you?
- state=offer caller=&#x27;go ahead&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **connecting**: Great. Connecting you to our AI assistant now. One moment.</pre></details>
<details><summary>dev-34</summary><pre>### dev-34

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=offer caller=&#x27;hello?&#x27; rule_label=&#x27;HEAR_CHECK&#x27; intent_llm=&#x27;HEAR_CHECK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hear_you**: Yes, I can hear you. Go ahead.
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_short**: Would you like me to connect you to the AI assistant now?
- state=offer caller=&#x27;no&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>dev-35</summary><pre>### dev-35

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;are you AI&#x27; rule_label=&#x27;IS_AI&#x27; intent_llm=&#x27;IS_AI&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **is_this_ai**: Yes, I&#x27;m an AI voice assistant from Ensue Soft. That&#x27;s exactly what we build, so you&#x27;re hearing the product right now. Want to see what the full version can do?
- state=offer caller=&#x27;okay okay bye&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>hold-01</summary><pre>### hold-01

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;who gave you my number&#x27; rule_label=&#x27;NUMBER_SOURCE&#x27; intent_llm=&#x27;NUMBER_SOURCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **number_source**: Fair question. Your number came from our business outreach list. If you&#x27;d rather not hear from us, just say so. Otherwise, may I show you the demo?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=offer caller=&#x27;idiot&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;rules_unclear&#x27;</pre></details>
<details><summary>hold-02</summary><pre>### hold-02

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=greet caller=&quot;I can&#x27;t hear you&quot; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;rules_unclear&#x27;</pre></details>
<details><summary>hold-03</summary><pre>### hold-03

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;yes&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hook**: Thanks. Quick heads up, I&#x27;m an AI voice assistant. We build voice agents for businesses, and this call is a live demo. Is that okay?
- state=hook caller=&#x27;wait—&#x27; rule_label=&#x27;HOLD&#x27; intent_llm=&#x27;HOLD&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **one_moment**: One moment please.
- state=hook caller=&quot;don&#x27;t call me&quot; rule_label=&#x27;DND&#x27; intent_llm=&#x27;DND&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **dnd**: Understood. We won&#x27;t call this number again. Sorry for the disturbance. Goodbye.</pre></details>
<details><summary>hold-04</summary><pre>### hold-04

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=greet caller=&#x27;harassment&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;rules_unclear&#x27;</pre></details>
<details><summary>hold-05</summary><pre>### hold-05

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;haan haan, bye&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>hold-06</summary><pre>### hold-06

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;haan&#x27; rule_label=&#x27;YES_WEAK&#x27; intent_llm=&#x27;YES_WEAK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hook**: Thanks. Quick heads up, I&#x27;m an AI voice assistant. We build voice agents for businesses, and this call is a live demo. Is that okay?
- state=hook caller=&#x27;haan ji connect karo&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **pitch_value**: Our agents answer calls around the clock, follow up with new leads within seconds, and book appointments. So your team only speaks to people who are ready to talk.
  - clip **pitch_demo**: And since you&#x27;re already talking to one, you can judge the quality yourself. It takes about two minutes, with no commitment.
  - clip **offer**: I can connect you with our AI assistant, who can show how this would work for your business. Shall I connect you?</pre></details>
<details><summary>hold-07</summary><pre>### hold-07

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;yes connect me&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **connecting**: Great. Connecting you to our AI assistant now. One moment.</pre></details>
<details><summary>hold-08</summary><pre>### hold-08

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;how did you get my number&#x27; rule_label=&#x27;NUMBER_SOURCE&#x27; intent_llm=&#x27;NUMBER_SOURCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **number_source**: Fair question. Your number came from our business outreach list. If you&#x27;d rather not hear from us, just say so. Otherwise, may I show you the demo?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=offer caller=&#x27;send email instead&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;llm&#x27; gate_action=&#x27;llm_override&#x27;</pre></details>
<details><summary>hold-09</summary><pre>### hold-09

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;driving&#x27; rule_label=&#x27;BUSY&#x27; intent_llm=&#x27;BUSY&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **busy_offer**: No problem at all. I can call you back later, or send a short summary instead. Which works better?
- state=busy caller=&#x27;call back in an hour&#x27; rule_label=&#x27;BUSY&#x27; intent_llm=&#x27;BUSY&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **callback_ok**: Understood. We&#x27;ll call you back at a better time. Thank you.</pre></details>
<details><summary>hold-10</summary><pre>### hold-10

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=greet caller=&#x27;english please&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;rules_unclear&#x27;</pre></details>
<details><summary>hold-11</summary><pre>### hold-11

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?</pre></details>
<details><summary>hold-12</summary><pre>### hold-12

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;yes connect me bye&#x27; rule_label=&#x27;NO&#x27; intent_llm=&#x27;NO&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **goodbye**: Thanks for your time. Have a good day. Goodbye.</pre></details>
<details><summary>hold-13</summary><pre>### hold-13

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;namaste&#x27; rule_label=&#x27;GREETING&#x27; intent_llm=&#x27;GREETING&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hook**: Thanks. Quick heads up, I&#x27;m an AI voice assistant. We build voice agents for businesses, and this call is a live demo. Is that okay?
- state=hook caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=hook caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=hook caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=hook caller=&#x27;meeting me hoon&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;rules_unclear&#x27;</pre></details>
<details><summary>hold-14</summary><pre>### hold-14

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=offer caller=&#x27;hmm&#x27; rule_label=&#x27;YES_WEAK&#x27; intent_llm=&#x27;YES_WEAK&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **offer_short**: Would you like me to connect you to the AI assistant now?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **still_there**: Hello? Are you still there?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **speak_up**: Sorry, the line is a bit faint. Could you speak up a little?
- state=offer caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **no_clear_answer**: I&#x27;m having trouble hearing you, so I&#x27;ll let you go. We&#x27;ll try again another time. Thank you, goodbye.
- state=offer caller=&#x27;sort&#x27; rule_label=&#x27;UNCLEAR&#x27; intent_llm=&#x27;SILENCE&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;rules_unclear&#x27;</pre></details>
<details><summary>hold-15</summary><pre>### hold-15

- state=greet caller=None rule_label=&#x27;&#x27; intent_llm=&#x27;&#x27; conf= accepted_by=&#x27;&#x27; gate_action=&#x27;&#x27;
  - clip **greet**: Hi, this is Garcia from Ensue Soft. Is this a good time to talk?
- state=greet caller=&#x27;yes&#x27; rule_label=&#x27;YES_EXPLICIT&#x27; intent_llm=&#x27;YES_EXPLICIT&#x27; conf= accepted_by=&#x27;rule&#x27; gate_action=&#x27;pass&#x27;
  - clip **hook**: Thanks. Quick heads up, I&#x27;m an AI voice assistant. We build voice agents for businesses, and this call is a live demo. Is that okay?</pre></details>

</details>
