export function validateRuntime(env, nodeVersion) {
  if (nodeVersion !== "26.13.0" || env.NODE_ENV !== "production" ||
      !["staging", "production", "operational_test"].includes(env.MIRA_RUNTIME_PROFILE) ||
      env.MIRA_OPERATOR_ENABLED !== "0" || env.MIRA_API_BASE_URL !== "http://127.0.0.1:8000" ||
      env.HOSTNAME !== "0.0.0.0" || env.PORT !== "3000") {
    throw new Error("Invalid runtime configuration");
  }
}
