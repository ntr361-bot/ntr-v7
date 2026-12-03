namespace 六合分析软件;

/// <summary>
/// V6.5 实验链：50期、100期、全部历史三条周期模型（长期档保留用于研究回测与自动学习预训练）。
/// </summary>
public static class V65ExperimentPipeline
{

    private static readonly V65RuleScoringEngine.WeightConfig Period50Weights = new()
    {
        FrequencyWeight = 0.16, RecentTrendWeight = 0.16, OmissionWeight = 0.20,
        HotColdWeight = 0.16, PeriodPatternWeight = 0.32, ConsecutiveWeight = 0
    };

    private static readonly V65RuleScoringEngine.WeightConfig Period100Weights = new()
    {
        FrequencyWeight = 0.24, RecentTrendWeight = 0.13, OmissionWeight = 0.16,
        HotColdWeight = 0.20, PeriodPatternWeight = 0.27, ConsecutiveWeight = 0
    };

    private static readonly V65RuleScoringEngine.WeightConfig AllHistoryWeights = new()
    {
        FrequencyWeight = 0.17, RecentTrendWeight = 0.17, OmissionWeight = 0.15,
        HotColdWeight = 0.17, PeriodPatternWeight = 0.34, ConsecutiveWeight = 0
    };


    public static V65RuleScoringEngine.WeightConfig GetWeightsForPeriods(int periods)
    {
        V65RuleScoringEngine.WeightConfig source = periods switch
        {
            50 => Period50Weights,
            100 => Period100Weights,
            AISettings.AllHistoryModeValue => AllHistoryWeights,
            _ => throw new ArgumentOutOfRangeException(nameof(periods), "V6.5实验只支持50期、100期和全部历史。")
        };
        return new V65RuleScoringEngine.WeightConfig
        {
            FrequencyWeight = source.FrequencyWeight,
            RecentTrendWeight = source.RecentTrendWeight,
            OmissionWeight = source.OmissionWeight,
            HotColdWeight = source.HotColdWeight,
            PeriodPatternWeight = source.PeriodPatternWeight,
            ConsecutiveWeight = source.ConsecutiveWeight
        };
    }
}
