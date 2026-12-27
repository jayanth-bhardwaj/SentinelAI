# Project analytics and Copilot

## Try it

1. Open a private project with dated numeric measurements. For a new website, allow at least 25 successful timed checks. You can also import a CSV with timestamps and a column such as `latency_ms` or `cpu_pct`.
2. Select **ML Analytics**. Each chart shows a single source and measurement in chronological order. The dashed line represents the latest comparison median. Orange points indicate a deviation. Open a finding to see the value, baseline window, score and reading.
3. Select **Investigate** or open an incident and select **Investigate with Copilot**. Review the evidence before acting. Each cited reading opens in **Readings**. If an older observation has left the dashboard window, the incident timeline may still retain its evidence.
4. Ask **AI Copilot** questions such as “Which checks failed?”, “What was peak CPU?” or “Explain incident #12”. Questions are independent. Use an incident number for context. The current view displays up to eight exchanges. Switching views clears the conversation.
5. Project owners can mark findings confirmed or expected. An expected finding is omitted from general Copilot anomaly summaries. Review status follows the measurement and metric until deletion or retention expiry. Changes are audited. Undoing a review returns it to the queue. Review labels affect the next saved model. Alert rules and incident status stay independent.

## How scoring works

Version 1 considers the 1,000 most recently received observations. It separates each source and each numeric field (latency in milliseconds, CPU, memory, database connection usage and disk percentages, inbound and outbound network rates in bytes per second or the configured custom value). Snapshots stay separate from live data. Numeric records without observation times are excluded. Incident rules continue to evaluate status and severity.

The server computes scores when a user opens Analytics, when new readings arrive with that tab open and when Copilot investigates. A project can have anomalies without any threshold incident. Scoring alone sends no alerts and runs no corrective action.

When no eligible saved model exists, rolling analysis starts with 24 earlier measurements. The next block of 64 measurements is evaluated against up to 128 preceding values. Equal timestamps stay on the same side of the comparison boundary. Blocks can grow to keep ties together. The comparison window advances after each block. New arrivals, late data and retention can change historical results.

- The baseline is the median. The robust scale is the largest of 1.4826 times the median absolute deviation, 2% of the absolute baseline and a noise floor. Floors are 5 ms, 1 percentage point for CPU, memory, database connection usage and disk, 1,024 bytes per second for each network direction, and 0.00000001 for custom values.
- A 32-tree Isolation Forest with seed 42 learns the normalized values. The displayed score is the negative of scikit-learn's score_samples result. A score of at least 0.60 and a distance of at least three robust scale units flags an unusual measurement. Higher scores mean the model isolated a point more easily. They have no probability interpretation.
- The baseline also flags changes at least six scale units away, including shifts from a constant training series. Constant data gets no forest score. The dashboard and Copilot identify which detectors flagged the reading. A forest finding below six scale units counts only toward the forest and combined results.
- The charts space observations equally. Review timestamps for real elapsed time. Trends, seasonal shifts, source changes and uneven sampling can generate false positives or hide changes. The model uses individual signals and does not infer causality.

## Model history

Each project keeps up to three versions per source and numeric metric. The first fit requires 40 dated samples. The worker checks about a minute after a new observation or review and refits after 24 new observations within that stream’s most recent 160 dated samples or a change in eligible review labels. Older backfills do not count toward this trigger. Project owners can **Pause retraining**, **Resume retraining** or use **Train now** to fit changed data sooner. Pausing leaves existing versions available for scoring. For older projects, use **Train now** or wait for a new measurement to queue the first check.

1. Take the most recent 160 measurements in time order from the analysis window. Reserve the final fifth for comparison, moving tied timestamps into the later partition. Require at least 24 earlier examples after excluding confirmed anomalies.
2. Compare median, distance-filtered forest and combined detection on the later data. The validation panel shows flag counts and matches on reviewed readings only. A flat training window uses the median alone. The comparison does not automatically choose a winner. Selected reviews are biased toward flagged readings and cannot measure overall accuracy.
3. Refit on up to 128 recent eligible values, including the validation interval. Exclude confirmed anomalies. Keep expected and unreviewed readings eligible. Persist normalization parameters and a numeric representation of the one-dimensional forest as inert JSON. Each model is private to its project. The optional Copilot language model is independent and remains unchanged.
4. For a later arrival, use the newest retained version whose training window ends before the observation timestamp and whose last arrival ID precedes this reading. This works even if fewer than 24 earlier measurements for this metric are still visible. Without a matching version, scoring requires 24 prior measurements in the current window. A finding shows its source version or rolling window. As old versions expire, historical scores can change.

The owner endpoint `POST /api/projects/{id}/models` accepts an `action` of `train`, `pause` or `resume` with the same authenticated request requirements as project writes. The analytics response exposes version summaries under `learning.streams`. The fitted parameters remain server-side. Training takes a snapshot under the project lock and releases the database connection during fitting. Ingestion can continue. If more readings arrive, automatic training schedules another pass. Pausing, changing a review or reducing retention invalidates an unfinished fit. The `learning.training` field indicates an active job. A second manual start returns HTTP 409. After an interruption, a five-minute claim expires and an enabled automatic job can run again. Owners lowering retention clear previous versions. Deleting a project deletes all its versions.

## Drift and capacity

Possible drift means the median of the last 12 values moved by at least three robust scale units from the previous 24–48 values. It may reflect an expected workload change. Check it against deploys, traffic and sampling changes.

For CPU, memory, disk and database connection usage the dashboard can project the time a linear trend reaches 100%. It uses up to the last 60 observations with at least 12 distinct timestamps over at least ten minutes. A gap longer than one third of the interval suppresses the estimate. The fitted increase must be at least two percentage points with R² of 0.8 or higher. The projection starts from the final observed value and must fall within three times the observed span and seven days. It describes the recorded period, which can be historical. Saturation is possible before 100%. Bursty or seasonal workloads may behave very differently.

## Reproducible evaluation

Run `python -m backend.evaluate` from the repository root. The test series has 800 synthetic latency observations spaced 60 seconds apart, cyclical variation, Gaussian noise and 27 labelled single-point shifts. It includes four unlabelled changes. The first 24 points provide history and the remaining 776 are scored using earlier windows only.

| Method | Detected | False positives | Missed | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Six-unit baseline | 11 | 0 | 16 | 100% | 40.7% |
| Distance-filtered forest | 20 | 4 | 7 | 83.3% | 74.1% |
| Combined v1 | 20 | 4 | 7 | 83.3% | 74.1% |

All matches are at the labelled sample itself. The benchmark measures point detection on the rolling path only. It cannot predict performance on an unlabelled production workload. Evaluate representative historical data before changing thresholds.

## Local AI and safeguards

Install Python 3.12 dependencies in a virtual environment from the repository root. A native C++ compiler and CMake may be needed when no compatible llama-cpp-python wheel is available. On Windows, use a suitable Visual C++ build environment. For a CPU-only Linux build with GCC, use the following commands.

```sh
CC=gcc CXX=g++ CMAKE_ARGS="-DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++" CMAKE_BUILD_PARALLEL_LEVEL=2 python -m pip install -r backend/requirements-copilot.txt
python -m backend.model
```

The second command installs the quantized [Qwen2.5-0.5B-Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) Q4_K_M weights under the ignored `.models` directory. It checks the pinned SHA-256 before activation. Allow about 491 MB for the file. Restart the API after installing it. With the base requirements alone, the interface falls back to local evidence search. The answer identifies the mode used. Inference is CPU-based on the API host, shared by requests in that process with a single inference lock.

Explicit metric names and common monitoring terms are matched directly. For other questions, the language model selects a monitoring topic. When a metric or incident is already identified, it can choose a suggested check instead. Each request uses at most one constrained model call. The application builds factual explanations, comparisons, possible contributing factors and citations from authorized observations and incident evidence. Questions outside these topics may be misunderstood. The model cannot run commands, connect to tools, read credentials, query the database independently or change projects. The backend restricts all retrieval to the signed-in project owner and excludes free-text incident notes from prompts. Questions are not saved to the database or sent to an external AI provider. Do not include sensitive information in questions.

This release does not provide unrestricted generative chat, document retrieval, autonomous remediation or a proven root cause. When the model is missing, occupied or fails validation, use the labelled evidence-only response. Session protection and a per-process limit of 12 questions per user per minute apply.
