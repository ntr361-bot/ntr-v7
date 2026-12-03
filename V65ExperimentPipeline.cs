namespace 六合分析软件;

public static class V65ExperimentPipeline
{
    private static readonly V65RuleScoringEngine.WeightConfig AllHistoryWeights = new()
    {
        FrequencyWeight = 0.17, RecentTrendWeight = 0.17, OmissionWeight = 0.15,
        HotColdWeight = 0.17, PeriodPatternWeight = 0.34, ConsecutiveWeight = 0
    };

    public static V65RuleScoringEngine.WeightConfig GetWeightsForPeriods(int periods)
    {
        if (periods != AISettings.AllHistoryModeValue)
            throw new ArgumentOutOfRangeException(nameof(periods), "V6.5 只支持全历史模型。");
        var source = AllHistoryWeights;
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
