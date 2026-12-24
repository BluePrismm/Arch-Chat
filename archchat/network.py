import json
import secrets
import urllib.error
import urllib.request
from urllib.parse import urlencode


class NetworkError(Exception):
    pass


class ArchChatClient:
    def __init__(self, server_url: str, token: str | None = None, timeout: float = 8.0):
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _request(self, method: str, path: str, data: dict | None = None, authenticated: bool = False):
        body = None if data is None else json.dumps(data).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if authenticated:
            if not self.token:
                raise NetworkError("You are not signed in.")
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(
            self.server_url + path,
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = response.read()
        except urllib.error.HTTPError as error:
            try:
                payload = error.read()
            finally:
                error.close()
            try:
                error_payload = json.loads(payload.decode("utf-8"))
                detail = error_payload.get("error", str(error)) if isinstance(error_payload, dict) else str(error)
            except (UnicodeDecodeError, json.JSONDecodeError):
                detail = str(error)
            raise NetworkError(detail) from error
        except urllib.error.URLError as error:
            raise NetworkError(f"Cannot reach the Arch Chat server: {error.reason}") from error
        if not payload:
            return {}
        try:
            return json.loads(payload.decode("utf-8"))
        except json.JSONDecodeError as error:
            raise NetworkError("The server returned an invalid response.") from error

    def request_verification(self, username: str, email: str) -> dict:
        return self._request("POST", "/verification/send", {"username": username, "email": email})

    @staticmethod
    def _validate_account_session(result: dict) -> str:
        if not isinstance(result, dict):
            raise NetworkError("The server returned an invalid account response. Check that the server is up to date.")
        token = result.get("token")
        username = result.get("username")
        if not isinstance(token, str) or not token.strip() or not isinstance(username, str) or not username.strip():
            raise NetworkError(
                "The server returned an incomplete account response. It may be outdated or misconfigured."
            )
        return token

    def register(self, username: str, password: str, email: str = "", code: str = "") -> dict:
        result = self._request("POST", "/register", {"username": username, "password": password, "email": email, "code": code})
        self.token = self._validate_account_session(result)
        return result

    def login(self, username: str, password: str) -> dict:
        result = self._request("POST", "/login", {"username": username, "password": password})
        self.token = self._validate_account_session(result)
        return result

    def change_username(self, username: str) -> dict:
        return self._request("POST", "/account/username", {"username": username}, authenticated=True)

    def heartbeat(self) -> dict:
        return self._request("POST", "/heartbeat", {}, authenticated=True)

    def poll(self, after_id: int = 0) -> dict:
        return self._request("GET", "/poll?" + urlencode({"after": after_id}), authenticated=True)

    def presence(self) -> dict:
        return self._request("GET", "/presence", authenticated=True)

    def friend_request(self, username: str) -> dict:
        return self._request("POST", "/friends/request", {"username": username}, authenticated=True)

    def friend_decision(self, username: str, accept: bool) -> dict:
        return self._request("POST", "/friends/decision", {"username": username, "accept": accept}, authenticated=True)

    def send(self, recipient: str, text: str) -> dict:
        return self._request("POST", "/messages", {"recipient": recipient, "text": text}, authenticated=True)

    def create_call(self, participants: list[str], kind: str = "voice", room: str = "") -> dict:
        return self._request(
            "POST",
            "/calls/create",
            {"participants": participants, "kind": kind, "room": room},
            authenticated=True,
        )

    def respond_to_call(self, call_id: str, action: str) -> dict:
        return self._request("POST", "/calls/respond", {"call_id": call_id, "action": action}, authenticated=True)

    def poll_calls(self, after_id: int = 0) -> dict:
        return self._request("GET", "/calls/poll?" + urlencode({"after": after_id}), authenticated=True)

    def logout(self) -> dict:
        result = self._request("POST", "/logout", {}, authenticated=True)
        self.token = None
        return result
