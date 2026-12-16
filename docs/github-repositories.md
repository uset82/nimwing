# Nimwing GitHub References

Repository links open current upstream branches. The pinned links identify the versions reviewed for Nimwing on December 15 and 16, 2026.

## Mobile control and Windows comparisons

| Repository | What we studied | Pinned source |
| --- | --- | --- |
| [Manina-AI/manina](https://github.com/Manina-AI/manina) | [Android and iPhone connections](https://github.com/Manina-AI/manina/blob/v0.2.20/docs/phones.md), local screen reads and actions. The optional wireless iPhone connection uses a separately installed Manina server. | [`v0.2.20`](https://github.com/Manina-AI/manina/tree/v0.2.20) |
| [DanielOu1208/stardive](https://github.com/DanielOu1208/stardive) | The [iPhone runner](https://github.com/DanielOu1208/stardive/blob/8fa7fbeda4468e36faa2881e6a627a3ad63b00f9/Core/RunnerClient/Sources/RunnerClient/RunnerClient.swift) and its numbered controls and gestures. Nimwing uses Appium XCUITest for USB. | [`8fa7fbed`](https://github.com/DanielOu1208/stardive/tree/8fa7fbeda4468e36faa2881e6a627a3ad63b00f9) |
| [lymvista/DeskDive](https://github.com/lymvista/DeskDive) | [Desktop MCP control](https://github.com/lymvista/DeskDive/blob/v0.2.0/README.md), local confirmation and user takeover. A desktop comparison only. | [`v0.2.0`](https://github.com/lymvista/DeskDive/tree/v0.2.0) |

These projects are separate from the Nimwing installer. See the [mobile behavior and acceptance checks](mobile/spec.md) for how Nimwing handles approvals and interruption. Upstream device tests do not establish Nimwing hardware compatibility.

## Desktop control

| Repository | Relevance to Nimwing | Pinned source |
| --- | --- | --- |
| [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall) | Upstream project (MIT License). Supplies core command grammar, element table, safety gate, and Windows UIA/capture primitives. | [`a6bd2ef7`](https://github.com/walidboulanouar/freefall/tree/a6bd2ef7f8ec3f9546e16b10a73d0e1864678286) |
| [kendrekaran/freefall](https://github.com/kendrekaran/freefall) | Reference comparison for voice and text computer-use workflows. | [`aaa45b7a`](https://github.com/kendrekaran/freefall/tree/aaa45b7acca9bf39474c058eced381e33ce3de07) |
| [saadkamal/opensky](https://github.com/saadkamal/opensky) | Inspiration for pointing markers, action review, and post-input visual change checks ([comparison spec](opensky/spec.md)). | [`a838a07d`](https://github.com/saadkamal/opensky/tree/a838a07d1c24d1f1a445f79e7a1f7fa44fb6ddb8) |
| [milind-soni/tiptour-macos](https://github.com/milind-soni/tiptour-macos) | Rechecking a selected control after the screen changes. See the [Windows comparison and offline Notepad experiment](tiptour.md). | [`f2740fc0`](https://github.com/milind-soni/tiptour-macos/tree/f2740fc0f54dc5eabd231b0975aa934faad216a9) |

## Agents and optional static analysis

| Repository | Relevance to Nimwing | Pinned source |
| --- | --- | --- |
| [stablyai/orca](https://github.com/stablyai/orca) | Optional agent coordination, isolated worker tasks and mobile progress updates. [Nimwing setup and limits](orca.md). | [`2d92cb40`](https://github.com/stablyai/orca/tree/2d92cb402d2a825323d798b5a3fac80e14e900a0) |
| [cosmicstack-labs/mercury-agent](https://github.com/cosmicstack-labs/mercury-agent) | Cross-client context persistence and tool permission boundaries. | [`f5b54b1a`](https://github.com/cosmicstack-labs/mercury-agent/tree/f5b54b1ad12a42b91de0b6f5088f3a104f994a72) |
| [morluto/rea](https://github.com/morluto/rea) | Optional local static analyzer used by `nimwing_rea` and Nimwing Studio. | [`0b80a7f1`](https://github.com/morluto/rea/tree/0b80a7f1662e2fe979c2fb85206362f5b1e13814) |

## Free API directories

| Repository | Relevance to Nimwing | Pinned source |
| --- | --- | --- |
| [RitOnchain/awesome-free-ai-apis](https://github.com/RitOnchain/awesome-free-ai-apis) | Candidate directory for evaluating free AI providers. | [`be44c5d6`](https://github.com/RitOnchain/awesome-free-ai-apis/tree/be44c5d654178be46d5e28854ef7d224fa5e30d1) |
| [public-apis/public-apis](https://github.com/public-apis/public-apis) | Public API directory for data integrations. | [`b1ac4b9b`](https://github.com/public-apis/public-apis/tree/b1ac4b9bf2c238d90c75fd59a1967a019d92ea65) |

Directory listings alone never guarantee zero pricing. Nimwing validates live OpenRouter catalog and endpoint prices before every external advisor or voice request.

## Related documentation

- [README](../README.md)
- [Windows Operator Guide](../NIMWING.md)
- [Android and iPhone setup](mobile.md)
- [Installation & MSI Guide](installation.md)
- [Verification Report](nimwing-verification.md)
- [Legacy Freefall Platform Separation](legacy-freefall.md)
