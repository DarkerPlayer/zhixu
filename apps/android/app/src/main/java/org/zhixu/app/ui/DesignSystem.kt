package org.zhixu.app.ui

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.view.ViewCompat
import org.zhixu.app.R
import org.zhixu.app.domain.Kind

internal class DesignSystem(private val context: Context) {
    fun px(resource: Int) = context.resources.getDimensionPixelSize(resource)
    fun color(resource: Int) = context.getColor(resource)

    fun shape(fill: Int, radius: Int = R.dimen.card_radius, outline: Boolean = false) =
        GradientDrawable().apply {
            setColor(color(fill))
            cornerRadius = px(radius).toFloat()
            if (outline) setStroke(px(R.dimen.stroke), color(R.color.hairline))
        }

    fun column(gap: Int = R.dimen.space_m) = stack(LinearLayout.VERTICAL, gap)
    fun row(gap: Int = R.dimen.space_s) = stack(LinearLayout.HORIZONTAL, gap).apply {
        gravity = Gravity.CENTER_VERTICAL
    }

    private fun stack(direction: Int, gap: Int) = LinearLayout(context).apply {
        orientation = direction
        dividerDrawable = GradientDrawable().apply {
            setColor(android.graphics.Color.TRANSPARENT)
            setSize(px(gap), px(gap))
        }
        showDividers = LinearLayout.SHOW_DIVIDER_MIDDLE
    }

    fun pad(view: View, horizontal: Int, vertical: Int = horizontal) {
        view.setPadding(px(horizontal), px(vertical), px(horizontal), px(vertical))
    }

    fun card(fill: Int = R.color.surface) = column().apply {
        background = shape(fill, outline = fill == R.color.surface)
        pad(this, R.dimen.space_l)
    }

    fun label(value: CharSequence, size: Int = R.dimen.type_body, tint: Int = R.color.ink) = TextView(context).apply {
        text = value
        setTextSize(TypedValue.COMPLEX_UNIT_PX, context.resources.getDimension(size))
        setTextColor(color(tint))
        setLineSpacing(px(R.dimen.stroke).toFloat(), 1.08f)
    }

    fun heading(value: String, display: Boolean = false) =
        label(value, if (display) R.dimen.type_display else R.dimen.type_section).apply {
            typeface = Typeface.create("serif", Typeface.BOLD)
            ViewCompat.setAccessibilityHeading(this, true)
        }

    fun field(hintId: Int, multiline: Boolean) = EditText(context).apply {
        setHint(hintId)
        setTextColor(color(R.color.ink))
        setHintTextColor(color(R.color.muted))
        setTextSize(TypedValue.COMPLEX_UNIT_PX, context.resources.getDimension(R.dimen.type_body))
        minHeight = px(R.dimen.min_target)
        setSingleLine(!multiline)
        if (multiline) {
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE
            minLines = 2
            maxLines = 7
            gravity = Gravity.TOP or Gravity.START
        }
        background = shape(R.color.paper, R.dimen.control_radius, true)
        pad(this, R.dimen.space_m)
    }

    fun button(value: String, primary: Boolean = false, action: () -> Unit) = Button(context).apply {
        text = value
        isAllCaps = false
        setTextSize(TypedValue.COMPLEX_UNIT_PX, context.resources.getDimension(R.dimen.type_small))
        minWidth = 0
        minimumWidth = 0
        minHeight = px(R.dimen.min_target)
        minimumHeight = minHeight
        stateListAnimator = null
        pad(this, R.dimen.space_s, R.dimen.space_xs)
        buttonAppearance(this, primary)
        setOnClickListener { action() }
    }

    fun buttonAppearance(button: Button, primary: Boolean, fill: Int = if (primary) R.color.forest else R.color.sage) {
        button.backgroundTintList = null
        button.background = RippleDrawable(ColorStateList.valueOf(color(R.color.ripple)), shape(fill, R.dimen.control_radius), null)
        button.setTextColor(color(if (primary) R.color.on_forest else R.color.ink))
    }

    fun action(card: View, description: String, onClick: () -> Unit) {
        card.contentDescription = description
        card.isFocusable = true
        card.foreground = RippleDrawable(ColorStateList.valueOf(color(R.color.ripple)), null, shape(R.color.surface))
        card.setOnClickListener { onClick() }
    }
}

internal fun LinearLayout.addFlexible(child: View) =
    addView(child, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))

internal val Kind.displayName: Int get() = when (this) {
    Kind.NOTE -> R.string.kind_note
    Kind.AUDIO -> R.string.kind_audio
    Kind.DOCUMENT -> R.string.kind_doc
    Kind.IMAGE -> R.string.kind_image
    Kind.VIDEO -> R.string.kind_video
    Kind.METRIC -> R.string.kind_metric
}
