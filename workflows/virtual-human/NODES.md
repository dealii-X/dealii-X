# Virtual Human workflow nodes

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
