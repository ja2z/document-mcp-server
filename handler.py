"""
Document MCP Server - AWS Lambda handler.
Exposes MCP over HTTP via Lambda Function URL.
Returns static text documents via the get_document tool.
"""

import json
import base64
import logging
import os

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

_DOCS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "documents")


def _load_documents():
    docs = {}
    if not os.path.isdir(_DOCS_DIR):
        return docs
    for entry in sorted(os.listdir(_DOCS_DIR)):
        if not entry.lower().endswith(".txt"):
            continue
        path = os.path.join(_DOCS_DIR, entry)
        if not os.path.isfile(path):
            continue
        name = os.path.splitext(entry)[0]
        with open(path, encoding="utf-8") as f:
            docs[name] = f.read()
    return docs


DOCUMENTS = _load_documents()
logger.info("cold_start documents_loaded=%s", len(DOCUMENTS))


def _build_get_document_tool():
    names = sorted(DOCUMENTS.keys())
    desc = (
        "Retrieve a named internal document by its document_name. "
        "Returns the full text content of the document. "
    )
    if names:
        desc += f"Available documents: {', '.join(names)}"
    else:
        desc += "No documents are currently configured."

    doc_name_schema = {
        "type": "string",
        "description": "The name of the document to retrieve.",
    }
    if names:
        doc_name_schema["enum"] = names

    return {
        "name": "get_document",
        "description": desc,
        "inputSchema": {
            "type": "object",
            "properties": {
                "document_name": doc_name_schema,
            },
            "required": ["document_name"],
        },
    }


GET_DOCUMENT_TOOL = _build_get_document_tool()

INITIALIZE_RESULT = {
    "protocolVersion": "2024-11-05",
    "serverInfo": {"name": "document-mcp-server", "version": "1.0.0"},
    "capabilities": {"tools": {"listChanged": False}},
}


def lambda_handler(event, context):
    """Lambda entry point. Handles HTTP requests from Lambda Function URL."""
    aws_request_id = getattr(context, "aws_request_id", "") if context else ""

    body = event.get("body", "{}")
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")

    try:
        mcp_request = json.loads(body) if body else {}
    except json.JSONDecodeError as e:
        logger.warning(
            "invalid_json aws_request_id=%s error=%s",
            aws_request_id,
            e,
        )
        return json_response(400, {"error": f"Invalid JSON: {e}"})

    if "method" not in mcp_request:
        logger.warning("missing_method aws_request_id=%s", aws_request_id)
        return json_response(400, {"error": "Missing method"})

    method = mcp_request.get("method")
    request_id = mcp_request.get("id")
    params = mcp_request.get("params", {})

    # JSON-RPC notifications have no "id" — they expect no response
    is_notification = "id" not in mcp_request
    if is_notification:
        logger.info(
            "mcp_notification aws_request_id=%s method=%s",
            aws_request_id,
            method,
        )
        return json_response(200, {})

    logger.info(
        "mcp_request aws_request_id=%s mcp_method=%s jsonrpc_id=%s",
        aws_request_id,
        method,
        request_id,
    )

    try:
        if method == "initialize":
            result = handle_initialize(params)
        elif method == "tools/list":
            result = handle_tools_list(params)
        elif method == "tools/call":
            result = handle_tools_call(params, aws_request_id)
        elif method == "resources/list":
            result = {"resources": []}
        elif method == "prompts/list":
            result = {"prompts": []}
        elif method == "ping":
            result = {}
        else:
            # Return a proper JSON-RPC error — never return HTTP 4xx for unknown
            # methods, as MCP clients may not handle non-200 responses correctly.
            logger.warning(
                "unknown_mcp_method aws_request_id=%s mcp_method=%s",
                aws_request_id,
                method,
            )
            return json_response(200, {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            })
    except Exception as e:
        logger.exception(
            "mcp_handler_error aws_request_id=%s mcp_method=%s jsonrpc_id=%s",
            aws_request_id,
            method,
            request_id,
        )
        return json_response(200, {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32603, "message": str(e)},
        })

    mcp_response = {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": result,
    }
    return json_response(200, mcp_response)


def handle_initialize(params):
    return INITIALIZE_RESULT


def handle_tools_list(params):
    return {"tools": [GET_DOCUMENT_TOOL]}


def handle_tools_call(params, aws_request_id=""):
    name = params.get("name")
    arguments = params.get("arguments", {})

    if name != "get_document":
        logger.warning(
            "unknown_tool aws_request_id=%s tool=%s",
            aws_request_id,
            name,
        )
        raise ValueError(f"Unknown tool: {name}")

    document_name = arguments.get("document_name")
    if not document_name:
        logger.warning(
            "missing_document_name aws_request_id=%s",
            aws_request_id,
        )
        raise ValueError("Missing required argument: document_name")

    logger.info(
        "tools/call aws_request_id=%s tool=%s document_name=%s",
        aws_request_id,
        name,
        document_name,
    )

    document = DOCUMENTS.get(document_name)
    if document is None:
        logger.warning(
            "document_not_found aws_request_id=%s document_name=%s",
            aws_request_id,
            document_name,
        )
        available = ", ".join(DOCUMENTS.keys())
        return {
            "content": [
                {
                    "type": "text",
                    "text": (
                        f"Document '{document_name}' not found. "
                        f"Available documents: {available}"
                    ),
                }
            ],
            "isError": True,
        }

    return {
        "content": [{"type": "text", "text": document}],
        "isError": False,
    }


def json_response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body) if isinstance(body, dict) else body,
    }
