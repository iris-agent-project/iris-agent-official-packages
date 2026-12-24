# 1Password

This extension lets your agents use the logins and keys you keep in 1Password, and saves new ones there. It works through a 1Password service account that you make, and it reaches only the vaults you choose for it.

## What it can and can't reach

- **It reaches the vaults you made** and gave the service account.
- **It can't reach 1Password's built-in vaults:** Personal, Private, Employee and the default Shared vault. 1Password allows no service account in them. To use a login from one, copy it to a vault you made.
- **It can't reach an account with an address of its own,** such as `company.1password.com`. It reaches accounts at `1password.com`, `1password.ca` and `1password.eu`.
- **It never deletes an item,** and it can't ask 1Password to.

| In 1Password | In My Agent |
|---|---|
| A Login, or a Password with a website | A login |
| An API Credential, or a Password with no website | A key |
| Anything else, such as a card or a note | Left out |

## Connect it

You need a 1Password account in which you can make service accounts. An administrator adds the extension to My Agent first.

To connect your 1Password, follow these steps:

1. On 1password.com, open **Developer**, then **Directory**. Under **Infrastructure Secrets Management**, select **Other**, then **Create a Service Account**.
2. Name it. Leave out the right to make vaults, which the extension doesn't use.
3. Choose the vaults your agents may use. For each one, open its settings and choose reading and writing.

   With reading alone, your agents can use what's there, and nothing new is saved. You can't change a service account's vaults or permissions later. To change them, make another one.
4. Create the account, and copy its token. 1Password shows the token once.
5. In My Agent, open **Keys and logins**, choose 1Password, and paste the token as its key.

My Agent tries the token at once and shows the vaults it opened.

**Caution:** the token opens everything in the vaults you chose. Treat it as you would a password.

## What happens when you save or change a login

- **A new login or key goes to the vault you picked.** 1Password doesn't tell the extension whether it may save in a vault, so you find out at the first save.
- **A changed password keeps the rest of the item:** the username, one-time code, notes and your own fields. 1Password keeps the old password in the item's history.
- **An item with a file attached isn't changed.** Neither is one with extra fields saved from a web page's form. Change its password in 1Password.
- **If you changed the item meanwhile,** nothing is written over it.

## Limits at 1Password

1Password limits how often a service account can ask. For individual and family accounts, the limit is 1,000 requests a day across all your service accounts. Signing in takes five requests, listing takes one for each vault and one more, and reading a login takes one. My Agent holds what it read for up to an hour, so it asks less often.

## Disconnect it

In My Agent, disconnect 1Password. The token still works at 1Password until you revoke it: on 1password.com, open **Developer**, then **Service accounts**, choose the account, and select **Revoke Token**.

## What it's built on

1Password's own library does the signing in and the encryption. The project compiles it from 1Password's published file, and the package carries it for each processor. [Its notices](program/lib/NOTICE.txt) say what it's made of. The library opens no connection. Its requests go through My Agent, to the addresses in [the manifest](manifest.json) alone.

The My Agent Project makes this extension. 1Password neither makes nor endorses it.
