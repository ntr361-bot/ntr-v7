namespace 六合分析软件;

/// <summary>
/// 开奖期号按北京时间日历年与三位年内序号编码（如 2026365、2027001）。
/// 跨年时下一期必须从 2026365 推进到 2027001，不能简单做数值加一。
/// </summary>
public static class IssueNumber
{
    public static long Next(long issue)
    {
        // 测试/旧数据中的短序号期号保留原有数值递增行为。
        if (issue < 2_000_000) return checked(issue + 1);

        int year = checked((int)(issue / 1000));
        int day = checked((int)(issue % 1000));
        int daysInYear = DateTime.IsLeapYear(year) ? 366 : 365;
        if (year < 2000 || day < 1 || day > daysInYear)
            throw new ArgumentOutOfRangeException(nameof(issue), issue, "无效的日历期号");

        return day < daysInYear
            ? issue + 1
            : (long)(year + 1) * 1000 + 1;
    }
}
