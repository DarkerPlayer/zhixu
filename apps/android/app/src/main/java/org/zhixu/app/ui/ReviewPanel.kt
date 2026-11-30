package org.zhixu.app.ui

import android.content.Context
import android.view.View
import android.widget.LinearLayout
import org.zhixu.app.R
import org.zhixu.app.insights.LocalInsight
import org.zhixu.app.insights.Passage

internal class ReviewPanel(private val context: Context, private val ui: DesignSystem) {
    private fun text(id: Int) = context.getString(id)

    fun render(panel: LinearLayout, insight: LocalInsight, compose: () -> Unit, passageView: (Passage) -> View) {
        panel.removeAllViews()
        val date = java.time.format.DateTimeFormatter.ofPattern("MM.dd")
        panel.addView(ui.label(context.getString(R.string.week_range, insight.weekStart.format(date),
            insight.weekEnd.minusDays(1).format(date)), R.dimen.type_small, R.color.muted))
        if (insight.total == 0) {
            panel.addView(ui.card(R.color.parchment).apply {
                addView(ui.heading(text(R.string.empty_week)))
                addView(ui.label(insight.prompt))
                addView(ui.button(text(R.string.write_note), true, compose))
            })
        }
        if (insight.total > 0 || insight.previousTotal > 0 || insight.streakDays > 0) {
            panel.addView(ui.card().apply {
                val metrics = ui.row()
                fun metric(label: Int, value: String) = ui.column(R.dimen.space_xs).apply {
                    addView(ui.label(text(label), R.dimen.type_small, R.color.muted))
                    addView(ui.heading(value))
                }
                metrics.addFlexible(metric(R.string.this_week, context.getString(R.string.count_records, insight.total)))
                metrics.addFlexible(metric(R.string.active_days, context.getString(R.string.count_days, insight.activeDays)))
                metrics.addFlexible(metric(R.string.streak, context.getString(R.string.count_days, insight.streakDays)))
                addView(metrics)
                val change = when {
                    insight.delta > 0 -> "+${insight.delta}"
                    insight.delta < 0 -> insight.delta.toString()
                    else -> text(R.string.unchanged)
                }
                addView(ui.label(context.getString(R.string.versus_last, insight.previousTotal, change),
                    R.dimen.type_small, R.color.muted))
            })
        }
        if (insight.total > 0) {
            panel.addView(ui.card().apply {
                addView(ui.heading(text(R.string.kinds)))
                for ((kind, count) in insight.kinds.filterValues { it > 0 }) {
                    addView(ui.row().apply {
                        addFlexible(ui.label(text(kind.displayName)))
                        addView(ui.label(context.getString(R.string.count_records, count)))
                    })
                }
            })
        }
        if (insight.keywords.isNotEmpty()) {
            panel.addView(ui.card(R.color.parchment).apply {
                addView(ui.heading(text(R.string.keywords)))
                addView(ui.label(text(R.string.keyword_note), R.dimen.type_small, R.color.muted))
                addView(ui.label(insight.keywords.joinToString("     ") { "${it.text} ×${it.count}" },
                    R.dimen.type_body, R.color.ochre))
            })
        }
        if (insight.highlights.isNotEmpty()) {
            panel.addView(ui.heading(text(R.string.highlights)))
            insight.highlights.forEach { panel.addView(passageView(it)) }
        }
        insight.memory?.let {
            panel.addView(ui.heading(text(R.string.memory)))
            panel.addView(passageView(it))
        }
        if (insight.total > 0) {
            panel.addView(ui.card(R.color.parchment).apply {
                addView(ui.heading(text(R.string.prompt)))
                addView(ui.label(insight.prompt))
            })
        }
    }
}
