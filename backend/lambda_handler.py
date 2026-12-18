"""AWS Lambda ASGI adapter for SAM / API Gateway deployment."""

try:
    from mangum import Mangum
    from app import app

    handler = Mangum(app)
except ImportError:
    def handler(event, context):  # type: ignore[no-untyped-def]
        return {"statusCode": 500, "body": "Install mangum for AWS Lambda deployment."}
