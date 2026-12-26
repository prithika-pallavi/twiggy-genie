"""One error type for every rule the shop enforces.

The REST API turns it into an HTTP status. The MCP server turns it into a tool error the model can read.
"""


class ShopError(Exception):
    def __init__(self, code: str, message: str, status: int = 409, next_step: str | None = None, **details):
        super().__init__(message)
        self.code = code
        self.message = message  # for the user
        self.next_step = next_step  # for the assistant
        self.status = status
        self.details = details
