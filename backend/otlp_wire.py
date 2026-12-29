"""Decode bounded OTLP requests. Preserve the same allowlist for both wire formats."""

import json

from fastapi import HTTPException, Request, Response

from .collectors import Signal


def classes(signal):
    from opentelemetry.proto.collector.logs.v1 import logs_service_pb2 as logs
    from opentelemetry.proto.collector.metrics.v1 import metrics_service_pb2 as metrics
    from opentelemetry.proto.collector.trace.v1 import trace_service_pb2 as traces

    return {
        "traces": (traces.ExportTraceServiceRequest, traces.ExportTraceServiceResponse),
        "logs": (logs.ExportLogsServiceRequest, logs.ExportLogsServiceResponse),
        "metrics": (
            metrics.ExportMetricsServiceRequest,
            metrics.ExportMetricsServiceResponse,
        ),
    }[signal]


def decode(signal, raw):
    from google.protobuf.json_format import MessageToDict
    from google.protobuf.message import DecodeError

    try:
        message = classes(signal)[0].FromString(raw)
    except DecodeError:
        raise HTTPException(400, "Invalid OTLP protobuf.") from None
    data = MessageToDict(message)
    # OTLP JSON requires hexadecimal IDs, protobuf's generic JSON mapping uses base64.
    if signal in ("traces", "logs"):
        from base64 import b64decode

        from .collectors import entries

        try:
            for _, record in entries(signal, data):
                for field in ("traceId", "spanId", "parentSpanId"):
                    if field in record:
                        record[field] = b64decode(record[field]).hex()
        except KeyError:
            raise HTTPException(400, "Missing OTLP records.") from None
    return data


async def payload(signal: Signal, request: Request):
    media = request.headers.get("content-type", "").split(";")[0].lower().strip()
    if request.headers.get("content-encoding", "identity") != "identity":
        raise HTTPException(415, "Send uncompressed OTLP.")
    raw = await request.body()
    if media == "application/x-protobuf":
        return raw, True
    if media != "application/json":
        raise HTTPException(415, "Use OTLP/HTTP JSON or protobuf.")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid OTLP JSON.") from None
    if not isinstance(data, dict):
        raise HTTPException(400, "Invalid OTLP JSON.")
    return data, False


def reply(signal, result):
    from google.protobuf.json_format import ParseDict

    message = ParseDict(result, classes(signal)[1]())
    return Response(message.SerializeToString(), media_type="application/x-protobuf")
