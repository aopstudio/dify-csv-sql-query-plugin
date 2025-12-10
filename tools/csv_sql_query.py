from collections.abc import Generator
from typing import Any, Optional
import io

import pandas as pd
import duckdb
from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage
from dify_plugin.file.file import File


class CSVSqlQueryTool(Tool):
    """
    A Dify tool that executes SQL on an uploaded CSV and returns results in either JSON or Markdown format.
    Uses DuckDB for fast in-memory querying (no disk I/O).
    """

    def _invoke(
        self,
        tool_parameters: dict[str, Any],
        user_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        app_id: Optional[str] = None,
        message_id: Optional[str] = None,
    ) -> Generator[ToolInvokeMessage]:
        # 获取参数
        csv_file: File = tool_parameters.get("csv_file")
        sql_query: str = tool_parameters.get("sql_query", "").strip()
        output_format: str = (tool_parameters.get("output_format") or "markdown").lower()

        if not isinstance(csv_file, File):
            raise ValueError("Parameter 'file' must be a valid uploaded file.")

        if csv_file.extension.lower() != ".csv":
            raise ValueError("Only .csv files are supported.")

        if not sql_query:
            raise ValueError("SQL query cannot be empty.")

        # 读取 CSV 到 DataFrame
        df = pd.read_csv(io.BytesIO(csv_file.blob))

        # 使用 DuckDB 执行查询（无需写入磁盘）
        con = duckdb.connect(":memory:")
        try:
            con.register("data", df)  # 注册为虚拟表 'data'
            result_df = con.execute(sql_query).fetchdf()
        finally:
            con.close()

        # 根据 format 返回不同格式
        if output_format == "json":
            # 转换 NaN/NaT 等为 None，确保 JSON 兼容
            records = result_df.where(pd.notnull(result_df), None).to_dict(orient="records")
            yield self.create_json_message({"result": records})
        else:  # 默认 markdown
            if result_df.empty:
                markdown = "_No results returned._"
            else:
                # 构建 Markdown 表格
                headers = "| " + " | ".join(str(col) for col in result_df.columns) + " |"
                separator = "| " + " | ".join("---" for _ in result_df.columns) + " |"
                rows = "\n".join(
                    "| " + " | ".join(_format_cell(cell) for cell in row) + " |"
                    for row in result_df.values
                )
                markdown = "\n".join([headers, separator, rows])
            yield self.create_text_message(markdown)


def _format_cell(value) -> str:
    """将单元格值安全转为字符串，处理 None、NaN 等"""
    if pd.isna(value):
        return ""
    elif isinstance(value, (int, float)):
        # 避免科学计数法，保留合理精度
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    else:
        return str(value).replace("|", "\\|")  # 转义管道符防止破坏表格