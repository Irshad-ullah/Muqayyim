import { metricsAggregator } from '../services/metricsService.js';
import { handleServerError } from '../../utils/serverError.js';

// @route   GET /api/admin/dashboard/metrics
// @desc    Full metrics breakdown from all registered providers
// @access  Admin
export const getDashboardMetrics = async (req, res) => {
  try {
    const metrics = await metricsAggregator.aggregate();
    return res.json({
      success: true,
      availableProviders: metricsAggregator.registeredKeys(),
      metrics,
    });
  } catch (error) {
    return handleServerError(res, req, error, { module: 'admin', message: 'Failed to fetch metrics' });
  }
};

// @route   GET /api/admin/dashboard/summary
// @desc    Flat KPI summary — safe defaults for unimplemented future modules
// @access  Admin
export const getDashboardSummary = async (req, res) => {
  try {
    const metrics = await metricsAggregator.aggregate(['users', 'cv', 'cvGenerator', 'interviews', 'quizzes']);
    const available = (m) => m && !m.error;

    return res.json({
      success: true,
      summary: {
        // Module 1 — User Management
        totalUsers: metrics.users?.totalUsers ?? 0,
        activeUsers: metrics.users?.activeUsers ?? 0,
        adminCount: metrics.users?.adminCount ?? 0,
        recentRegistrations: metrics.users?.recentRegistrations ?? 0,

        // Module 2 — CV Parsing
        uploadedCVs: metrics.cv?.totalUploaded ?? 0,
        parsedCVs: metrics.cv?.parsedCVs ?? 0,

        // Module 3 — Profile Builder
        githubConnected: metrics.users?.githubConnected ?? 0,

        // Module 4 — CV Generator
        cvsGenerated: metrics.cvGenerator?.totalGenerated ?? 0,

        // Module 7 — skill verification (graded full quizzes; passed = skill verified)
        quizzesTaken: available(metrics.quizzes) ? metrics.quizzes.taken : 'unavailable',
        quizzesPassed: available(metrics.quizzes) ? metrics.quizzes.passed : 'unavailable',

        // Module 8 — mock interviews (InterviewService; 'unavailable' when it is down — the page still loads)
        interviewsConducted: available(metrics.interviews) ? metrics.interviews.completed : 'unavailable',
        interviewsTotal: available(metrics.interviews) ? metrics.interviews.total : 'unavailable',

        // Future modules — graceful defaults (not hardcoded fake data)
        learningProgress: 'not_available',
        careerMatches: 'not_available',
      },
    });
  } catch (error) {
    return handleServerError(res, req, error, { module: 'admin', message: 'Failed to fetch summary' });
  }
};
