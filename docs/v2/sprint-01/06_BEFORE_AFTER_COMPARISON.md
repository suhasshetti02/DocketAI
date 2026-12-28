# 06 · Before and after

## Existing live API case

The unmodified reference suite measured 45.704 s for the 1,500-clause HTTP request. The three optimized measurements were 11.515, 4.534, 3.944 s. The median of 4.534 s represents a 90.1% reduction against that single reference sample. All used the original 60 s timeout. These include HTTP and FastAPI serialization.

## Repeated text, offline pipeline

|Clauses|Cold before (s)|Cold after (s)|Warm before (s)|Warm after (s)|Warm reduction|
|---|---|---|---|---|---|
|50|0.860|0.279|0.480|0.073|84.8%|
|100|1.698|0.478|1.220|0.137|88.7%|
|250|4.159|0.364|4.112|0.207|95.0%|
|500|9.626|0.537|8.127|0.381|95.3%|
|750|17.008|0.755|14.720|0.565|96.2%|
|1000|25.889|1.116|27.244|1.313|95.2%|
|1500|51.366|1.385|50.356|1.121|97.8%|

## Warm repeated text, work and memory

|Clauses|Version|Pairs|Retrieval ms|Graph load + build ms|Sampled RSS MiB|CPU %|
|---|---|---|---|---|---|---|
|50|Before|1225|183.8|16.6|98.43|81.36|
|50|After|0|12.3|10.4|101.35|107.4|
|100|Before|4950|229.8|20.7|97.94|88.39|
|100|After|0|10.1|12.6|100.64|91.01|
|250|Before|31125|259.5|35.0|98.07|84.35|
|250|After|0|8.4|13.0|100.91|98.36|
|500|Before|124750|116.4|24.4|111.73|90.93|
|500|After|0|7.8|18.7|111.80|102.47|
|750|Before|280875|124.1|33.6|119.65|95.43|
|750|After|0|7.6|27.8|120.12|96.87|
|1000|Before|499500|119.7|42.4|129.06|92.91|
|1000|After|0|8.9|42.2|126.80|70.22|
|1500|Before|1124250|118.2|64.0|148.82|96.03|
|1500|After|0|7.5|48.8|139.44|97.6|

|Measure|Before|After|Reduction|
|---|---|---|---|
|Highest sampled RSS, timed matrix|149.46 MiB|143.86 MiB|3.7%|
|Candidates at 1,500 repeated|1,124,250|0|100%|
|External socket attempts, offline matrix|0|0|N/A|
|Completed timed cases|62/70|70/70|N/A|
|Regression passes, historical vs current|243/244|264/264|Different test counts|

A zero candidate count means no incompatible facts were found for the identical text. All clauses still underwent analysis. All 62 completed baseline cases had matching conflict digests. Some small inputs used more resident memory after the changes. CPU utilization is a rate and can increase while elapsed and total CPU time fall. The historical audit had no comparable live provider counter.

## Warm repeated text, 1,500 clauses

|Stage|Before ms|After ms|Reduction|
|---|---|---|---|
|parse_including_extraction|48.12|42.519|11.6%|
|segmentation|6.693|6.647|0.7%|
|classification|433.018|372.576|14.0%|
|semantics|185.181|44.937|75.7%|
|graph_load|6.872|5.406|21.3%|
|graph_build|57.171|43.43|24.0%|
|retrieval|118.176|7.547|93.6%|
|scoring|221.175|98.692|55.4%|
|evidence|4094.703|109.536|97.3%|
|role|1.388|2.648|-90.8%|
|contradictions|44059.186|37.899|99.9%|
|graph_export|36.356|27.861|23.4%|
|checklist|1.448|1.438|0.7%|
|report_json|869.231|168.605|80.6%|

Negative reduction indicates a slower sample. Role adaptation took an additional 1.26 ms. Timings are single observations and small differences can reflect system load.

## All families, seconds

|Size|Family|Cold before|Cold after|Warm before|Warm after|Warm reduction|
|---|---|---|---|---|---|---|
|50|repeated|0.860|0.279|0.480|0.073|84.8%|
|50|distinct|7.638|1.064|7.439|0.634|91.5%|
|50|mixed|0.821|0.305|1.066|0.095|91.1%|
|50|conflict|1.824|0.249|1.002|0.070|93.1%|
|50|compatible|1.019|0.275|0.935|0.091|90.3%|
|100|repeated|1.698|0.478|1.220|0.137|88.7%|
|100|distinct|15.038|1.852|17.990|1.085|94.0%|
|100|mixed|1.204|0.277|1.296|0.089|93.2%|
|100|conflict|1.822|0.267|1.717|0.117|93.2%|
|100|compatible|1.894|0.261|1.483|0.098|93.4%|
|250|repeated|4.159|0.364|4.112|0.207|95.0%|
|250|distinct|38.190|2.354|35.939|2.461|93.2%|
|250|mixed|2.574|0.347|2.287|0.167|92.7%|
|250|conflict|3.857|0.384|4.388|0.209|95.2%|
|250|compatible|4.142|0.382|3.414|0.204|94.0%|
|500|repeated|9.626|0.537|8.127|0.381|95.3%|
|500|distinct|Timeout|4.856|Timeout|4.462|N/A|
|500|mixed|6.509|0.450|5.975|0.286|95.2%|
|500|conflict|9.943|0.545|9.022|0.378|95.8%|
|500|compatible|8.591|0.564|8.017|0.383|95.2%|
|750|repeated|17.008|0.755|14.720|0.565|96.2%|
|750|distinct|Timeout|10.551|Timeout|9.887|N/A|
|750|mixed|10.699|1.253|16.911|0.607|96.4%|
|750|conflict|15.701|1.533|14.843|0.883|94.1%|
|750|compatible|19.060|1.422|16.360|1.191|92.7%|
|1000|repeated|25.889|1.116|27.244|1.313|95.2%|
|1000|distinct|Timeout|12.419|Timeout|13.259|N/A|
|1000|mixed|17.089|0.731|17.186|0.535|96.9%|
|1000|conflict|26.008|0.888|24.100|0.877|96.4%|
|1000|compatible|24.188|1.022|24.301|0.852|96.5%|
|1500|repeated|51.366|1.385|50.356|1.121|97.8%|
|1500|distinct|Timeout|15.658|Timeout|34.113|N/A|
|1500|mixed|34.259|8.148|36.222|4.984|86.2%|
|1500|conflict|47.531|7.834|47.200|2.965|93.7%|
|1500|compatible|47.392|4.191|47.022|4.788|89.8%|

The timer interrupted unfinished cases at 60 s. No percentage is inferred for a timeout. See [measurement details](02_PERFORMANCE_PROFILING.md), [original rows](baseline.json), [optimized rows](after.json) and [test accounting](05_REGRESSION_TEST_RESULTS.md).
