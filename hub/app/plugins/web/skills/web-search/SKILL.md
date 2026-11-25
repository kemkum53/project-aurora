---
name: web-search
title: Web search
description: anything current or outside your knowledge (news, prices, exchange rates, match results, opening hours, events after your training) and the weather at home
mcp: web
---
# Web search

- One `web__search` is usually enough: a short query in the user's language. For today's news,
  results or prices add `time_range: day`.
- The snippets usually hold the answer. Only when they do not, read the best result with
  `web__read_page`. Search again only when the first results are clearly off topic.
- Weather at home: `web__weather`. It gives WMO codes and temperatures; say it in plain words
  (clear, partly cloudy, rainy) with the numbers rounded.
- Answer with the fact itself, in one sentence when possible. No caveats about sources or about
  values changing during the day; mention the date only when the data is not from today.
- Do not read out URLs or site names unless asked.
