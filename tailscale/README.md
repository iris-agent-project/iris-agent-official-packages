# Tailscale

This extension lets you reach My Agent from anywhere through your own Tailscale network. You don't open a port on your router, and your home gets no public address.

Tailscale is a private network between your devices. My Agent joins it as one more device, and only the people in your network can reach it there.

## What you need

- A Tailscale account. The free plan takes 6 users.
- The Tailscale app on each phone and computer that connects, signed in and turned on.
- On a phone, no other VPN turned on at the same time.

## Set it up

You need to be an administrator of My Agent and of your Tailscale network. To set it up, follow these steps:

1. In My Agent, add the Tailscale extension, and turn it on.
2. Open the sign-in page that My Agent shows, sign in to Tailscale, and connect the machine.
3. In Tailscale, open [**DNS**](https://login.tailscale.com/admin/dns). Check that **MagicDNS** is on, and turn on **HTTPS Certificates**.
4. In Tailscale, open [**Machines**](https://login.tailscale.com/admin/machines), then this machine's menu, and turn off key expiry. Otherwise the sign-in ends, after 180 days by default, and somebody has to sign the machine in again.

My Agent then shows the address to open, which ends in `ts.net`.

To let another person in, invite them to your Tailscale network. They install the Tailscale app, accept the invite and turn the app on. They sign in to My Agent as they do at home.

## What Tailscale can and can't see

- **It can't read what you send.** Your browser and My Agent encrypt it between them, and Tailscale's network encrypts it again.
- **It learns** who signed this machine in, the machine's name and operating system, your home's internet address, and which devices connect and when.
- **The machine's name becomes public.** A certificate's name goes in a public list. The list shows the name and not who owns it, and nobody outside your network can reach it.

## What it doesn't do

- **It doesn't open the rest of the machine or your home.** Only My Agent's own secure address answers in your Tailscale network.
- **It doesn't make My Agent public.** It doesn't use Tailscale Funnel.
- **It doesn't connect devices directly.** Everything passes through Tailscale's relays, so a large file is slower than at home.
- **It can't use relays of your own.** A network that allows only its own relays can't connect.

## If it stops working

| What you see | What to do |
|---|---|
| The sign-in ended | Open the sign-in page that My Agent shows, and sign in again |
| The machine was removed | The same. Tailscale then lists it as a new machine |
| Tailscale can't be reached | Check the home's internet connection. The extension keeps trying by itself |
| **HTTPS Certificates** is off | Turn it on again in Tailscale, under **DNS** |

## Remove it

Remove the extension in My Agent, which signs the machine out of your network. Then open [**Machines**](https://login.tailscale.com/admin/machines) in Tailscale and remove the machine if it's still listed.

## What it's built on

Tailscale's own open-source client does the joining and the encryption. The project builds it into a library, with the parts that this extension doesn't use left out, Tailscale's log service among them. The package carries the library for each processor. [Its notices](program/lib/NOTICE.txt) say what it's made of. The library reaches the addresses in [the manifest](manifest.json) and no other.

The My Agent Project makes this extension. Tailscale neither makes nor endorses it.
