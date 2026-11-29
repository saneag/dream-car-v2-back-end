export const getVersion = () => ({
    commit: process.env.GIT_COMMIT || 'unknown',
    builtAt: process.env.BUILT_AT || null,
    environment: process.env.NODE_ENV || 'development',
});
