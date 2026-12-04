
from __future__ import annotations

import html as html_module
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

__version__ = "0.1.2"

app = typer.Typer(
    help=(
        "CodeMRI — instant code quality reports for your Python projects. "
        "Scan files or folders for style issues, complexity hotspots, "
        "and an overall health score."
    )
)

console = Console()

RADON_EXCLUDES = (
    "*venv*/*,.venv/*,*/venv/*,*/.venv/*,*/env/*,env/*,"
    "*/__pycache__/*,__pycache__/*,*/node_modules/*"
)

RANK_PENALTIES = {
    "A": 0,
    "B": 5,
    "C": 15,
    "D": 30,
    "E": 45,
    "F": 60,
}

GRADE_COLORS = {
    "A": "#22c55e",
    "B": "#84cc16",
    "C": "#eab308",
    "D": "#f97316",
    "F": "#ef4444",
}

STYLE_WEIGHTS = {
    "E999": 8,
    "F821": 8,
    "F823": 7,
    "F811": 5,
    "F401": 2,
    "F841": 2,
    "I001": 1,
    "PLR1711": 1,
    "SIM102": 1,
}


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=lambda value: (
            console.print(f"CodeMRI version {__version__}")
            or (_ for _ in ()).throw(typer.Exit())
            if value
            else None
        ),
        is_eager=True,
        help="Show the version and exit.",
    ),
):
    """CodeMRI — code quality analysis for Python projects."""


def run_ruff(path: str):
    """Run Ruff and return its JSON issues."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            path,
            "--output-format=json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode not in (0, 1):
        raise RuntimeError(
            f"Ruff failed:\n{result.stderr or result.stdout}"
        )

    if not result.stdout.strip():
        return []

    return json.loads(result.stdout)


def run_radon_complexity(path: str):
    """Run Radon and return its JSON complexity results."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "radon",
            "cc",
            path,
            "-j",
            "-e",
            RADON_EXCLUDES,
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"Radon failed:\n{result.stderr or result.stdout}"
        )

    if not result.stdout.strip():
        return {}

    return json.loads(result.stdout)


def count_lines_of_code(
    path: str,
    complexity_data: dict | None = None,
) -> int:
    """Count lines across all Python source files."""
    excluded_dirs = {
        ".git",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        "node_modules",
        ".tox",
        "build",
        "dist",
    }

    if os.path.isfile(path):
        files = [path] if path.lower().endswith(".py") else []
    else:
        files = []

        for root, dirs, filenames in os.walk(path):
            dirs[:] = [
                directory
                for directory in dirs
                if directory not in excluded_dirs
            ]

            for filename in filenames:
                if filename.lower().endswith(".py"):
                    files.append(os.path.join(root, filename))

    total_lines = 0

    for file in files:
        try:
            with open(
                file,
                "r",
                encoding="utf-8",
                errors="ignore",
            ) as source:
                total_lines += sum(1 for _ in source)

        except OSError:
            continue

    return total_lines


def calculate_style_score(issues: list) -> float:
    """
    Calculate style health using weighted Ruff issues.

    Each issue receives a penalty based on its severity.
    Adding unrelated clean files does not increase the score.
    """
    total_penalty = 0

    for issue in issues:
        code = issue.get("code", "")
        total_penalty += STYLE_WEIGHTS.get(code, 2)

    score = 100 - total_penalty

    return round(max(0, min(100, score)), 2)


def calculate_complexity_score(complexity_data: dict) -> float:
    """
    Calculate complexity health using Radon ranks.

    Class summary blocks are excluded to avoid
    counting class summaries alongside their methods.
    """
    blocks = []

    for file_blocks in complexity_data.values():
        for block in file_blocks:
            if block.get("type") == "class":
                continue

            blocks.append(block)

    if not blocks:
        return 100.0

    total_penalty = sum(
        RANK_PENALTIES.get(block.get("rank", "A"), 0)
        for block in blocks
    )

    average_penalty = total_penalty / len(blocks)
    score = 100 - average_penalty

    return round(max(0, min(100, score)), 2)


def grade_and_color(score: float):
    """Convert a numerical score into a letter grade and color."""
    if score >= 90:
        return "A", "bright_green"
    elif score >= 75:
        return "B", "green"
    elif score >= 60:
        return "C", "yellow"
    elif score >= 40:
        return "D", "orange3"
    else:
        return "F", "red"


def build_worst_offenders(
    complexity_data: dict,
    issues: list,
    limit: int = 5,
):
    """Identify functions with the highest combined severity."""
    issues_per_file = {}

    for issue in issues:
        filename = os.path.normcase(
            os.path.abspath(issue.get("filename", ""))
        )

        issues_per_file[filename] = (
            issues_per_file.get(filename, 0) + 1
        )

    offenders = []

    for file, blocks in complexity_data.items():
        normalized_file = os.path.normcase(os.path.abspath(file))

        file_issue_count = issues_per_file.get(
            normalized_file,
            0,
        )

        for block in blocks:
            if block.get("type") == "class":
                continue

            rank = block.get("rank", "A")
            complexity_penalty = RANK_PENALTIES.get(rank, 0)
            style_penalty = file_issue_count * 2

            severity = complexity_penalty + style_penalty

            if severity > 0:
                offenders.append(
                    {
                        "file": file,
                        "function": block.get("name", "?"),
                        "complexity": block.get("complexity", "?"),
                        "rank": rank,
                        "severity": severity,
                    }
                )

    offenders.sort(
        key=lambda offender: offender["severity"],
        reverse=True,
    )

    return offenders[:limit]


def get_db_path(path: str) -> str:
    """Return the database location for a scanned path."""
    base_dir = (
        path
        if os.path.isdir(path)
        else os.path.dirname(path) or "."
    )

    return os.path.join(base_dir, ".codemri_history.db")


def save_run_to_history(
    path: str,
    overall_score: int,
    style_score: float,
    complexity_score: float,
):
    """Save a completed scan to the SQLite history database."""
    db_path = get_db_path(path)

    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                overall_score INTEGER NOT NULL,
                style_score REAL NOT NULL,
                complexity_score REAL NOT NULL
            )
            """
        )

        cursor.execute(
            """
            INSERT INTO runs (
                timestamp,
                overall_score,
                style_score,
                complexity_score
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                datetime.now().isoformat(timespec="seconds"),
                overall_score,
                style_score,
                complexity_score,
            ),
        )


def load_history(path: str, limit: int = 10):
    """Load the latest scan records."""
    db_path = get_db_path(path)

    if not os.path.exists(db_path):
        return []

    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT timestamp, overall_score, style_score,
                   complexity_score
            FROM runs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        )

        rows = cursor.fetchall()

    return list(reversed(rows))


HTML_TEMPLATE = """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>CodeMRI Code Quality Report</title>
<style>
body {
    font-family: -apple-system, Segoe UI, sans-serif;
    background: #0f172a;
    color: #e2e8f0;
    padding: 40px;
}
h1 { color: #f8fafc; }
.score-panel {
    background: #1e293b;
    border-left: 6px solid __COLOR__;
    padding: 24px;
    border-radius: 8px;
    margin: 20px 0;
}
.score {
    font-size: 48px;
    font-weight: bold;
    color: __COLOR__;
}
.grade {
    font-size: 24px;
    color: __COLOR__;
}
.subscore {
    display: inline-block;
    margin-right: 40px;
    margin-top: 10px;
}
table {
    width: 100%;
    border-collapse: collapse;
    margin-top: 16px;
    background: #1e293b;
}
th {
    background: #334155;
    text-align: left;
    padding: 10px;
    color: #94a3b8;
}
td {
    padding: 10px;
    border-top: 1px solid #334155;
    font-size: 14px;
}
.badge {
    padding: 2px 10px;
    border-radius: 4px;
    color: white;
    font-weight: bold;
}
.section-title {
    margin-top: 40px;
    color: #f8fafc;
}
.meta {
    color: #94a3b8;
    font-size: 13px;
}
</style>
</head>
<body>
<h1>CodeMRI Code Quality Report</h1>
<p class="meta">Path: __PATH__ | Generated: __TIMESTAMP__</p>

<div class="score-panel">
    <div class="score">__SCORE__/100</div>
    <div class="grade">Grade: __GRADE__</div>
    <div class="subscore">Style: __STYLE_SCORE__/100</div>
    <div class="subscore">Complexity: __COMPLEXITY_SCORE__/100</div>
</div>

<h2 class="section-title">Worst Offenders</h2>
<table>
<tr><th>File</th><th>Function</th><th>Complexity</th><th>Rank</th></tr>
__OFFENDERS_ROWS__
</table>

<h2 class="section-title">Style Issues</h2>
<table>
<tr><th>File</th><th>Line</th><th>Code</th><th>Message</th></tr>
__ISSUES_ROWS__
</table>
</body>
</html>
"""


def generate_html_report(
    path,
    overall_score,
    grade,
    style_score,
    complexity_score,
    issues,
    complexity_data,
    worst_offenders,
    output_file="codemri_report.html",
):
    """Generate a standalone HTML code quality report."""
    color = GRADE_COLORS.get(grade, "#6b7280")

    offenders_rows = ""

    for offender in worst_offenders:
        rank_color = GRADE_COLORS.get(
            offender["rank"],
            "#6b7280",
        )

        offenders_rows += (
            "<tr><td>"
            + html_module.escape(str(offender["file"]))
            + "</td><td>"
            + html_module.escape(str(offender["function"]))
            + "</td><td>"
            + html_module.escape(str(offender["complexity"]))
            + "</td><td><span class='badge' style='background:"
            + rank_color
            + "'>"
            + html_module.escape(str(offender["rank"]))
            + "</span></td></tr>"
        )

    if not offenders_rows:
        offenders_rows = (
            "<tr><td colspan='4'>No major offenders found</td></tr>"
        )

    issues_rows = ""

    for issue in issues[:20]:
        filename = issue.get("filename", "?")
        line = issue.get("location", {}).get("row", "?")
        code = issue.get("code", "?")
        message = issue.get("message", "?")

        issues_rows += (
            "<tr><td>"
            + html_module.escape(str(filename))
            + "</td><td>"
            + html_module.escape(str(line))
            + "</td><td>"
            + html_module.escape(str(code))
            + "</td><td>"
            + html_module.escape(str(message))
            + "</td></tr>"
        )

    if not issues_rows:
        issues_rows = (
            "<tr><td colspan='4'>No style issues found</td></tr>"
        )

    html_content = HTML_TEMPLATE

    replacements = {
        "__COLOR__": color,
        "__PATH__": html_module.escape(str(path)),
        "__TIMESTAMP__": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "__SCORE__": str(overall_score),
        "__GRADE__": str(grade),
        "__STYLE_SCORE__": str(round(style_score)),
        "__COMPLEXITY_SCORE__": str(round(complexity_score)),
        "__OFFENDERS_ROWS__": offenders_rows,
        "__ISSUES_ROWS__": issues_rows,
    }

    for placeholder, value in replacements.items():
        html_content = html_content.replace(placeholder, value)

    with open(output_file, "w", encoding="utf-8") as file:
        file.write(html_content)

    return output_file


@app.command()
def scan(
    path: str = typer.Argument(
        ".",
        help="Path to the file or directory to analyze",
    ),
    html: bool = typer.Option(
        False,
        "--html",
        help="Generate a shareable HTML report",
    ),
):
    """Analyze code quality for the given path."""
    if not os.path.exists(path):
        console.print(
            f"[bold red]Path does not exist:[/bold red] {path}"
        )
        raise typer.Exit(code=1)

    console.print(
        f"[bold cyan]Scanning:[/bold cyan] {path}\n"
    )

    try:
        issues = run_ruff(path)
        complexity_data = run_radon_complexity(path)

    except (RuntimeError, json.JSONDecodeError) as error:
        console.print(
            f"[bold red]Analysis failed:[/bold red] {error}"
        )
        raise typer.Exit(code=1)

    loc = count_lines_of_code(path, complexity_data)

    style_score = calculate_style_score(issues)
    complexity_score = calculate_complexity_score(complexity_data)

    overall_score = round(
        (style_score * 0.5) + (complexity_score * 0.5)
    )

    grade, color = grade_and_color(overall_score)

    save_run_to_history(
        path,
        overall_score,
        style_score,
        complexity_score,
    )

    console.print(
        Panel(
            (
                f"[bold {color}]{overall_score}/100[/bold {color}]"
                f"   Grade: [bold {color}]{grade}[/bold {color}]"
            ),
            title="Overall Code Health",
            border_style=color,
        )
    )

    console.print(
        f"\n[bold]Style score:[/bold] {round(style_score)}/100 "
        f"({len(issues)} issues across {loc} lines)"
    )

    console.print(
        f"[bold]Complexity score:[/bold] "
        f"{round(complexity_score)}/100 "
        f"({len(complexity_data)} files analyzed)\n"
    )

    worst_offenders = build_worst_offenders(
        complexity_data,
        issues,
    )

    if worst_offenders:
        offenders_table = Table(
            show_header=True,
            header_style="bold red",
            title="Worst Offenders",
        )

        offenders_table.add_column("File")
        offenders_table.add_column("Function")
        offenders_table.add_column("Complexity")
        offenders_table.add_column("Rank")

        for offender in worst_offenders:
            offenders_table.add_row(
                offender["file"],
                offender["function"],
                str(offender["complexity"]),
                offender["rank"],
            )

        console.print(offenders_table)
        console.print()

    if issues:
        issues_table = Table(
            show_header=True,
            header_style="bold magenta",
            title="Style Issues",
        )

        issues_table.add_column("File")
        issues_table.add_column("Line")
        issues_table.add_column("Code")
        issues_table.add_column("Message")

        for issue in issues[:10]:
            issues_table.add_row(
                os.path.basename(issue.get("filename", "?")),
                str(issue.get("location", {}).get("row", "?")),
                issue.get("code", "?"),
                issue.get("message", "?"),
            )

        console.print(issues_table)

    if html:
        output_file = generate_html_report(
            path,
            overall_score,
            grade,
            style_score,
            complexity_score,
            issues,
            complexity_data,
            worst_offenders,
        )

        full_path = os.path.abspath(output_file)

        console.print(
            "\n[bold green]HTML report generated:[/bold green] "
            f"{full_path}"
        )


@app.command()
def history(
    path: str = typer.Argument(
        ".",
        help="Path whose scan history to show",
    ),
):
    """Show score trends across previous scans."""
    rows = load_history(path)

    if not rows:
        console.print(
            "[yellow]No scan history found yet. "
            "Run 'codemri scan' first.[/yellow]"
        )
        return

    table = Table(
        show_header=True,
        header_style="bold cyan",
        title="Score History",
    )

    table.add_column("Timestamp")
    table.add_column("Overall")
    table.add_column("Style")
    table.add_column("Complexity")
    table.add_column("Trend")

    previous_score = None

    for timestamp, overall_score, style_score, complexity_score in rows:
        if previous_score is None:
            trend = "—"
        elif overall_score > previous_score:
            trend = "[green]▲ improving[/green]"
        elif overall_score < previous_score:
            trend = "[red]▼ declining[/red]"
        else:
            trend = "[dim]● stable[/dim]"

        previous_score = overall_score

        table.add_row(
            timestamp,
            f"{overall_score}/100",
            f"{round(style_score)}/100",
            f"{round(complexity_score)}/100",
            trend,
        )

    console.print(table)


if __name__ == "__main__":
    app()
