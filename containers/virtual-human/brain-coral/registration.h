#pragma once

#include <coral.h>
#include <coral_log.h>
#include <coral_plugin.h>
#include <nlohmann/json.hpp>

namespace
{
  using MPIEnvironment = dealii::Utilities::MPI::MPI_InitFinalize;
  std::unique_ptr<MPIEnvironment> mpi_environment;

  class BrainElastodynamics
  {
  public:
    explicit BrainElastodynamics(const std::string &parameter_file)
      : parameter_file(parameter_file)
    {}

    void
    run()
    {
      int initialized = 0;
      MPI_Initialized(&initialized);
      if (initialized == 0)
        throw std::runtime_error("The brain elastodynamics graph requires MPI");
      run_coupled_problem(parameter_file);
    }

  private:
    std::string parameter_file;
  };
} // namespace

CORAL_PLUGIN_EXPORT const char *
coral_plugin_name()
{
  return "virtual-human-brain";
}

CORAL_PLUGIN_EXPORT int
coral_load_plugin(const char *configuration, const CoralLogger *logger)
{
  coral_active_logger = logger;
  coral_active_plugin_name = coral_plugin_name();
  try
    {
      if (configuration != nullptr)
        {
          const auto plugin = nlohmann::json::parse(configuration);
          if (plugin.contains("MPI") && plugin["MPI"].value("enabled", false))
            {
              int initialized = 0;
              MPI_Initialized(&initialized);
              if (initialized == 0)
                {
                  int argc = 0;
                  char **argv = nullptr;
                  mpi_environment = std::make_unique<MPIEnvironment>(
                    argc, argv, plugin["MPI"].value("max_num_threads", 1u));
                }
            }
        }

      const std::string name = "ImmersX::BrainMetricFlowXElastodynamics";
      coral::detail::set_type_alias<std::string>("std::string");
      coral::NodeObject::register_elementary_type<std::string>();
      coral::detail::set_type_alias<BrainElastodynamics>(name);
      coral::NodeObject::register_type<BrainElastodynamics, const std::string &>(
        "parameter_file");
      coral::NodeObject::register_method<BrainElastodynamics, void>(
        &BrainElastodynamics::run, {name + "::run", "workflow"});
    }
  catch (const std::exception &error)
    {
      coral_log_error("%s", error.what());
      return 1;
    }
  return 0;
}

CORAL_PLUGIN_EXPORT void
coral_unload_plugin()
{
  mpi_environment.reset();
}
