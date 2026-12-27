"""Top-level soap_adapter package (re-exports Starr Health Core v1 SOAP 1.1 client)."""

from backend.app.services.soap_client import SoapError, StarrSoapClient, soap_client

__all__ = ["SoapError", "StarrSoapClient", "soap_client"]
