from pydantic import BaseModel


class PfaWebhookResponse(BaseModel):
    ok: bool = True
    ignored: bool = False
    action: str | None = None
