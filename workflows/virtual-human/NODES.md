# Virtual Human workflow nodes

## Executable demo graph

| Node | Output and consumers |
|---|---|
| MOX profile, simulation size and time window | A checked request with `normal_pressure` or `severe_hypertension`, one of the five dataset sizes, and the two absolute MOX times. Every solver stage consumes the same request. |
| Systemic circulation | Native MetricFlowX PVD, selected cardiac waveform, and a fresh signed `downstream.csv`. The liver and brain stages consume the same file. |
| Liver | ImmersX–MetricFlowX displacement, flow and pressure-jump collections. |
| Regional brain | The CORAL node executing ImmersX–MetricFlowX writes displacement, flow and pressure-jump collections. |
| Lungs and alveolar wall | Bilateral 4C tissue fields from the independent MOX pulmonary circuit and ExaDG wall fields driven by the freshly sampled 4C deformation. |

## Paper replay graph


| Group | Input | Native result |
| --- | --- | --- |
| MOX iHEART | Selected pressure profile, signed cardiac history and circulatory parameters | Recorded CSV and SHA-256 receipt |
| Detailed systemic Z-Anatomy | Exact 540-bed MetricFlowX fit for the selected MOX profile | Systemic PVD, fitted grid and terminal connections, exact deck, pressure audit and mapped organ forcing |
| ImmersX liver | Detailed proper hepatic flow and intrahepatic IVC waveform, prescribed portal reservoir and dome traction | Solid, flow and pressure-jump collections and provenance |
| ExaBrain M1 | Detailed left M1 lumen area and the selected beat window | Perivascular replay collection on its native clock |
| ImmersX whole brain | Detailed left M1 flow and mapped left external jugular pressure | Native solid, flow and pressure jump |
| ImmersX whole brain via CORAL | Same selected regional deck, native CCO archive and boundary CSVs | Optional coupled elastodynamics solve using the registered CORAL app body |
| 4C bilateral Z-Anatomy lungs | The selected MOX pulmonary circuit and the five-lobe atlas geometry | Atlas-coordinate tissue and network series, root flows and lobe volume; the severe series includes the endpoint continuation |
| ExaDG alveolar cell | Validated 4C deformation gradient of the selected lobe-5 element for the same pressure profile | Periodic native cell displacement and strain, prescribed path, and macroscopic quantities |

Organ results retain their native clocks. The film's affine alveolar lens and the periodic ExaDG cell replay are separate visualizations of the pulmonary response.
