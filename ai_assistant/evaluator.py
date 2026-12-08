from collections import defaultdict
import inspect
import traceback
from dotenv import load_dotenv
import gradio as gr
import pandas as pd

from evaluation.eval import evaluate_all_answers, evaluate_all_retrieval

load_dotenv(override=True)

# Retrieval thresholds
MRR_GREEN = 0.90
MRR_AMBER = 0.75
NDCG_GREEN = 0.90
NDCG_AMBER = 0.75
COVERAGE_GREEN = 90.0
COVERAGE_AMBER = 75.0

# Answer thresholds (1-5 scale)
ANSWER_GREEN = 4.5
ANSWER_AMBER = 4.0

THRESHOLDS: dict[str, tuple[float, float]] = {
    "mrr": (MRR_GREEN, MRR_AMBER),
    "ndcg": (NDCG_GREEN, NDCG_AMBER),
    "coverage": (COVERAGE_GREEN, COVERAGE_AMBER),
    "accuracy": (ANSWER_GREEN, ANSWER_AMBER),
    "completeness": (ANSWER_GREEN, ANSWER_AMBER),
    "relevance": (ANSWER_GREEN, ANSWER_AMBER),
}


def get_color(value: float, metric_type: str) -> str:
    """Return green, orange, or red based on metric thresholds."""
    bounds = THRESHOLDS.get(metric_type)
    if bounds is None:
        return "black"
    green_threshold, amber_threshold = bounds
    if value >= green_threshold:
        return "green"
    if value >= amber_threshold:
        return "orange"
    return "red"


def format_metric_html(
    label: str,
    value: float,
    metric_type: str,
    is_percentage: bool = False,
    score_format: bool = False,
) -> str:
    """Render a metric card with threshold border and score color."""
    color = get_color(value, metric_type)
    if is_percentage:
        value_str = f"{value:.1f}%"
    elif score_format:
        value_str = f"{value:.2f}/5"
    else:
        value_str = f"{value:.4f}"

    return f"""
    <div style="margin: 10px 0; padding: 15px; background-color: #f5f5f5; border-radius: 8px; border-left: 5px solid {color};">
        <div style="font-size: 14px; color: #666; margin-bottom: 5px;">{label}</div>
        <div style="font-size: 28px; font-weight: bold; color: {color};">{value_str}</div>
    </div>
    """


def _status_html(message: str, is_error: bool = False) -> str:
    """Render status, empty-state, or error banner HTML."""
    if is_error:
        return (
            "<div style='padding: 16px; color: #721c24; background-color: #f8d7da; "
            f"border: 1px solid #f5c6cb; border-radius: 8px;'>{message}</div>"
        )
    return (
        f"<div style='padding: 20px; text-align: center; color: #666; "
        f"background-color: #f8f9fa; border-radius: 8px;'>{message}</div>"
    )


def run_retrieval_evaluation(progress=gr.Progress()):
    """Run retrieval evaluation and return summary HTML and category MRR DataFrame."""
    empty_df = pd.DataFrame({"Category": pd.Series(dtype="str"), "Average MRR": pd.Series(dtype="float")})
    try:
        total_mrr = 0.0
        total_ndcg = 0.0
        total_coverage = 0.0
        category_mrr: dict[str, list[float]] = defaultdict(list)
        count = 0

        for test, result, prog_value in evaluate_all_retrieval():
            count += 1
            mrr = float(getattr(result, "mrr", 0.0) or 0.0)
            ndcg = float(getattr(result, "ndcg", 0.0) or 0.0)
            coverage = float(getattr(result, "keyword_coverage", 0.0) or 0.0)
            category = getattr(test, "category", None) or "Uncategorized"

            total_mrr += mrr
            total_ndcg += ndcg
            total_coverage += coverage
            category_mrr[category].append(mrr)

            if prog_value is not None:
                progress(prog_value, desc=f"Evaluating retrieval {count}...")

        if count == 0:
            return _status_html("No retrieval evaluation items found in evaluation/tests.jsonl."), empty_df

        avg_mrr = total_mrr / count
        avg_ndcg = total_ndcg / count
        avg_coverage = total_coverage / count

        final_html = f"""
        <div style="padding: 0;">
            {format_metric_html("Mean Reciprocal Rank (MRR)", avg_mrr, "mrr")}
            {format_metric_html("Normalized DCG (nDCG)", avg_ndcg, "ndcg")}
            {format_metric_html("Keyword Coverage", avg_coverage, "coverage", is_percentage=True)}
            <div style="margin-top: 20px; padding: 10px; background-color: #d4edda; border-radius: 5px; text-align: center; border: 1px solid #c3e6cb;">
                <span style="font-size: 14px; color: #155724; font-weight: bold;">✓ Evaluation Complete: {count} tests</span>
            </div>
        </div>
        """

        category_rows = [
            {"Category": category, "Average MRR": sum(scores) / len(scores)}
            for category, scores in category_mrr.items()
        ]
        df = pd.DataFrame(category_rows)
        return final_html, df

    except Exception as exc:
        traceback.print_exc()
        return _status_html(f"<strong>Retrieval Evaluation Failed:</strong> {exc}", is_error=True), empty_df


def run_answer_evaluation(progress=gr.Progress()):
    """Run answer evaluation and return summary HTML and category accuracy DataFrame."""
    empty_df = pd.DataFrame(
        {"Category": pd.Series(dtype="str"), "Average Accuracy": pd.Series(dtype="float")}
    )
    try:
        total_accuracy = 0.0
        total_completeness = 0.0
        total_relevance = 0.0
        category_accuracy: dict[str, list[float]] = defaultdict(list)
        count = 0

        for test, result, prog_value in evaluate_all_answers():
            count += 1
            accuracy = float(getattr(result, "accuracy", 0.0) or 0.0)
            completeness = float(getattr(result, "completeness", 0.0) or 0.0)
            relevance = float(getattr(result, "relevance", 0.0) or 0.0)
            category = getattr(test, "category", None) or "Uncategorized"

            total_accuracy += accuracy
            total_completeness += completeness
            total_relevance += relevance
            category_accuracy[category].append(accuracy)

            if prog_value is not None:
                progress(prog_value, desc=f"Evaluating answer {count}...")

        if count == 0:
            return _status_html("No answer evaluation items found in evaluation/tests.jsonl."), empty_df

        avg_accuracy = total_accuracy / count
        avg_completeness = total_completeness / count
        avg_relevance = total_relevance / count

        final_html = f"""
        <div style="padding: 0;">
            {format_metric_html("Accuracy", avg_accuracy, "accuracy", score_format=True)}
            {format_metric_html("Completeness", avg_completeness, "completeness", score_format=True)}
            {format_metric_html("Relevance", avg_relevance, "relevance", score_format=True)}
            <div style="margin-top: 20px; padding: 10px; background-color: #d4edda; border-radius: 5px; text-align: center; border: 1px solid #c3e6cb;">
                <span style="font-size: 14px; color: #155724; font-weight: bold;">✓ Evaluation Complete: {count} tests</span>
            </div>
        </div>
        """

        category_rows = [
            {"Category": category, "Average Accuracy": sum(scores) / len(scores)}
            for category, scores in category_accuracy.items()
        ]
        df = pd.DataFrame(category_rows)
        return final_html, df

    except Exception as exc:
        traceback.print_exc()
        return _status_html(f"<strong>Answer Evaluation Failed:</strong> {exc}", is_error=True), empty_df


def main():
    """Launch the Tour RAG Gradio evaluation dashboard."""
    theme = gr.themes.Soft(font=["Inter", "system-ui", "sans-serif"])
    blocks_kwargs: dict = {"title": "Tour RAG Evaluation Dashboard"}
    launch_kwargs: dict = {"inbrowser": True}

    if "theme" in inspect.signature(gr.Blocks.__init__).parameters:
        blocks_kwargs["theme"] = theme
    else:
        launch_kwargs["theme"] = theme

    with gr.Blocks(**blocks_kwargs) as app:
        gr.Markdown("# 📊 Tour RAG Evaluation Dashboard")
        gr.Markdown("Evaluate retrieval and answer quality across critical, important, and helpful tour knowledge")

        gr.Markdown("## 🔍 Retrieval Evaluation")
        retrieval_button = gr.Button("Run Retrieval Evaluation", variant="primary", size="lg")

        with gr.Row():
            with gr.Column(scale=1):
                retrieval_metrics = gr.HTML(_status_html("Click 'Run Retrieval Evaluation' to start"))
            with gr.Column(scale=1):
                retrieval_chart = gr.BarPlot(
                    x="Category",
                    y="Average MRR",
                    title="Average MRR by Category",
                    y_lim=[0, 1],
                    height=400,
                )

        gr.Markdown("## 💬 Answer Evaluation")
        answer_button = gr.Button("Run Answer Evaluation", variant="primary", size="lg")

        with gr.Row():
            with gr.Column(scale=1):
                answer_metrics = gr.HTML(_status_html("Click 'Run Answer Evaluation' to start"))
            with gr.Column(scale=1):
                answer_chart = gr.BarPlot(
                    x="Category",
                    y="Average Accuracy",
                    title="Average Accuracy by Category",
                    y_lim=[0, 5],
                    height=400,
                )

        retrieval_button.click(
            fn=lambda: gr.update(interactive=False, value="Running Retrieval Evaluation..."),
            outputs=[retrieval_button],
        ).then(
            fn=run_retrieval_evaluation,
            outputs=[retrieval_metrics, retrieval_chart],
        ).then(
            fn=lambda: gr.update(interactive=True, value="Run Retrieval Evaluation"),
            outputs=[retrieval_button],
        )

        answer_button.click(
            fn=lambda: gr.update(interactive=False, value="Running Answer Evaluation..."),
            outputs=[answer_button],
        ).then(
            fn=run_answer_evaluation,
            outputs=[answer_metrics, answer_chart],
        ).then(
            fn=lambda: gr.update(interactive=True, value="Run Answer Evaluation"),
            outputs=[answer_button],
        )

    app.launch(**launch_kwargs)


if __name__ == "__main__":
    main()