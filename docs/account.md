# Link a LumiLang account (optional)

[Back to the README](../README.md)

Home Assistant works fully without an account. *Add integration → LumiLang → Link a LumiLang account* asks
for the account service's address (`https://lumilang.ai` unless you type another), shows a code
and a link, and finishes once the code is approved in a browser (OAuth device grant, client
`df-ha`, no secret). The tokens live in that config entry, the refresh token rotates on use, and the top of the Displays
page says *Signed in as NAME* with *Unlink*, which revokes the grant; while none is linked it offers *Connect LumiLang
account* there. A refused refresh asks to sign in again, there or under Settings → Devices & services; an unreachable service changes nothing else. Endpoints come from the service's discovery document
but are always dialled at the address given, so a Home Assistant inside a cluster may use the service's in-cluster plain HTTP address.
