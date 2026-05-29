"""CLI: 영수증 이미지 한 장을 받아서 JSON 추출 결과 출력.

사용 예:
    python -m prototype.cli samples/receipt_001.jpg
    python -m prototype.cli samples/receipt_001.jpg --backend claude
    python -m prototype.cli samples/receipt_001.jpg --verify
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax

from .extractor import get_extractor
from .postprocess import postprocess
from .verify import verify_registration_number

app = typer.Typer(help="日本適格請求書 OCR プロトタイプ")
console = Console()


@app.command()
def extract(
    image: Annotated[Path, typer.Argument(help="영수증 이미지 경로")],
    model: Annotated[str | None, typer.Option(help="Ollama 모델 이름 override")] = None,
    verify: Annotated[bool, typer.Option(help="国税庁 등록번호 조회")] = False,
    output: Annotated[Path | None, typer.Option(help="결과 JSON 저장 경로")] = None,
) -> None:
    if not image.exists():
        console.print(f"[red]이미지 파일을 찾을 수 없습니다: {image}[/red]")
        raise typer.Exit(1)

    kwargs = {}
    if model:
        kwargs["model"] = model

    console.print(f"[cyan]Image:[/cyan] {image}")

    extractor = get_extractor("ollama", **kwargs)

    with console.status("[yellow]추출 중...[/yellow]"):
        result = extractor.extract(image)

    console.print(f"[green]추출 완료 ({result.elapsed_ms} ms)[/green]")

    invoice = postprocess(
        result.raw_json,
        engine_name=result.engine_name,
        image_hash=result.image_hash,
        elapsed_ms=result.elapsed_ms,
    )

    if verify and invoice.issuer.registration_number:
        with console.status("[yellow]国税庁 등록번호 조회 중...[/yellow]"):
            vr = verify_registration_number(invoice.issuer.registration_number)
        invoice.issuer.registration_verified = vr.verified
        if vr.error:
            console.print(f"[yellow]등록번호 조회: {vr.error}[/yellow]")
        elif vr.verified:
            console.print(
                f"[green]등록번호 확인됨:[/green] {vr.registered_name} "
                f"(등록일 {vr.registration_date})"
            )

    output_json = invoice.model_dump_json(indent=2, exclude_none=False)

    console.print(
        Panel(
            Syntax(output_json, "json", theme="monokai", word_wrap=True),
            title="추출 결과",
            border_style="green" if invoice.compliance.is_qualified_invoice else "yellow",
        )
    )

    if invoice.compliance.is_qualified_invoice:
        console.print("[bold green]✓ 적격청구서 요건 충족[/bold green]")
    else:
        console.print(
            f"[bold yellow]✗ 적격청구서 요건 미충족 — 누락 항목: "
            f"{', '.join(invoice.compliance.missing_required_fields)}[/bold yellow]"
        )

    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(output_json, encoding="utf-8")
        console.print(f"[cyan]결과 저장: {output}[/cyan]")


@app.command()
def schema() -> None:
    """현재 출력 스키마를 JSON Schema 형식으로 출력."""
    from .schema import InvoiceExtraction

    print(json.dumps(InvoiceExtraction.model_json_schema(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    app()
