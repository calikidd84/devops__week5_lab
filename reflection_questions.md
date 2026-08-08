# Reflection Questions — Week 5 Part B

## 1. How did input token count correlate with log window size? Was the relationship linear?

Based on the run data, the agent processed 48 error log lines (extracted from the full 332-line log file) and produced **1,614 input tokens** and **468 output tokens**.

The relationship between log window size and input token count is **approximately linear**. Each log line averages roughly 80–100 characters, and tokenization (using a BPE-style tokenizer) typically yields ~1 token per 3–4 characters. So a 100-character log line produces ~25–33 tokens. Doubling the log window roughly doubles the input token count, since the system prompt and tool definitions contribute a fixed overhead (~500 tokens) that becomes less significant as log volume grows.

The overhead is important at small window sizes. For the first 10 lines, a disproportionate share of tokens comes from the system prompt. But beyond ~50 lines, the log content dominates and the relationship becomes nearly linear.

## 2. At what rate would your agent's LLM cost accumulate if it processed 10 log windows per minute, 24/7 for a month?

Using the measured token counts and current pricing:

| Parameter | Value |
|---|---|
| Input tokens per call | 1,614 |
| Output tokens per call | 468 |
| Calls per minute | 10 |
| Minutes per hour | 60 |
| Hours per day | 24 |
| Days per month | 30 |

**Monthly totals:**
- Calls: 10 × 60 × 24 × 30 = **432,000 calls/month**
- Input tokens: 432,000 × 1,614 = **697,248,000 tokens/month** (~697M)
- Output tokens: 432,000 × 468 = **202,176,000 tokens/month** (~202M)

**Estimated cost** (using Meta Llama 3.1 8B pricing on OpenRouter: ~$0.20/M input, ~$0.20/M output):
- Input cost: 697M × $0.20/M = **$139.45**
- Output cost: 202M × $0.20/M = **$40.44**
- **Total: ~$179.89/month**

If using a more expensive model (e.g., Claude Sonnet at ~$3/M input, $15/M output), the cost would jump to **~$5,123/month** — orders of magnitude higher.

## 3. What guardrail would you add to prevent runaway costs?

Several layered guardrails:

1. **Per-call token budget**: Enforce a hard cap on `max_tokens` (e.g., 2048) so no single invocation can consume unbounded output tokens.
2. **Rate limiting**: Use a token bucket or sliding window to cap requests per minute (e.g., 5 calls/min). This is the single most effective guardrail since cost scales linearly with call volume.
3. **Daily/monthly spend cap**: Track cumulative token usage in a simple counter or Redis key. When the budget threshold is hit (e.g., $10/day), return a cached/template response instead of calling the LLM.
4. **Input truncation**: Before sending logs to the LLM, truncate to a maximum character count (e.g., 4000 chars) so large log windows don't explode input costs.
5. **Model fallback**: If the primary model's cost exceeds a threshold, automatically downgrade to a cheaper model (e.g., switch from Claude to Llama) for lower-stakes analysis.

The most critical is **rate limiting** — it directly bounds the worst-case cost and prevents a single misbehaving caller from draining the budget.

## 4. What would a production-grade dashboard for this agent look like? List five metrics you would track.

1. **LLM Calls per Minute (throughput)**: Tracks the request rate hitting the agent. Spikes indicate traffic surges or retry storms; sustained increases may exceed cost budgets.

2. **P50/P95/P99 Latency (ms)**: End-to-end response time from the agent. High P99 with acceptable P50 suggests occasional LLM timeouts or slow tool calls that need investigation.

3. **Token Usage (input + output, broken down by model)**: Tracks actual token consumption over time. Essential for cost forecasting and detecting prompt bloat (drift in input token count for the same task).

4. **Error Rate (LLM failures + tool failures)**: Percentage of calls that fall back to template reports or fail entirely. Rising error rates may indicate API key exhaustion, rate limit hits, or downstream service degradation.

5. **Cost per Call ($)**: Derived metric = (input_tokens × price_per_input_token + output_tokens × price_per_output_token). Tracking this over time catches model pricing changes and prompt efficiency regressions. Set alerts when it exceeds a threshold.

**Bonus metric**: Accuracy of generated reports (human-rated or auto-scored against a rubric) — because a fast, cheap agent that produces garbage reports is worse than no agent at all.
