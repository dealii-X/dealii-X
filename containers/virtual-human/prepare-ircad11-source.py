"""Write an explicit receipt after publishing the IRCAD11 startup checkpoint."""

from pathlib import Path
import sys

source = Path(sys.argv[1])
text = source.read_text()
heading = 'std::cout << "Saved coupled initial state and derivative at t="'
if text.count(heading) != 1:
    raise ValueError(f"{source}: unknown IRCAD11 checkpoint writer")
offset = text.index(";\n", text.index(heading)) + 2
source.write_text(text[:offset] + '''            if (std::getenv("IRCAD11_EXIT_AFTER_INITIAL_STATE") != nullptr)
              {
                ircad11_checkpoint::collective(MPI_COMM_WORLD, [](const unsigned int rank) {
                  if (rank == 0)
                    {
                      std::ofstream ready;
                      ready.exceptions(std::ios::failbit | std::ios::badbit);
                      ready.open("initial-state-ready.txt");
                      ready << "initial-state/attempt-1\\n";
                      ready.close();
                    }
                });
                return;
              }
''' + text[offset:])

header = source.with_name("steady_checkpoint.h")
text = header.read_text()
line = '      std::filesystem::copy_file(parameters, staging / "parameters.prm");'
if text.count(line) != 1:
    raise ValueError(f"{header}: unknown checkpoint parameter copy")
# Keep the bytes identical on Docker bind mounts where copy_file can fail.
header.write_text(text.replace(line, '''      std::ofstream parameters_copy;
      parameters_copy.exceptions(std::ios::failbit | std::ios::badbit);
      parameters_copy.open(staging / "parameters.prm", std::ios::binary);
      parameters_copy << text_contents(parameters);
      parameters_copy.close();'''))
