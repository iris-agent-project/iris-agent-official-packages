// Command tags prints the build tags that leave out of Tailscale's client all
// that the library doesn't use. What stays, by Tailscale's own names:
//
//   - netstack: the network inside the program, in place of the machine's.
//   - useproxy: the system's proxy, which is the program's only way out.
//   - acme: publishing the certificate authority's answer.
//   - bakedroots: the authorities it trusts, since the program's view has no
//     list of them.
//   - health and ipnbus: how the client stands.
//
// So its log service (logtail) and direct connections (udptransport) are left
// out, and no setting brings them back.
package main

import (
	"fmt"
	"strings"

	"tailscale.com/feature/featuretags"
)

func main() {
	fmt.Print(strings.Join(featuretags.MinTags("netstack", "useproxy", "acme", "bakedroots", "health", "ipnbus"), ","))
}
