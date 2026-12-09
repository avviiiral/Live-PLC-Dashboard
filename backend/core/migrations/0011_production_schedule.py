from decimal import Decimal

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models

MODE_CHOICES = [("INHERIT", "Inherit from production line"), ("CUSTOM", "Custom station configuration")]


class Migration(migrations.Migration):
    """Additive only: new nullable/defaulted columns and two new tables."""

    dependencies = [
        ("core", "0010_station_maintenance"),
    ]

    operations = [
        migrations.AddField(
            model_name="productionline",
            name="default_ideal_cycle_time_seconds",
            field=models.DecimalField(
                blank=True, decimal_places=3, max_digits=9, null=True,
                validators=[django.core.validators.MinValueValidator(Decimal("0.001"))],
            ),
        ),
        migrations.AddConstraint(
            model_name="productionline",
            constraint=models.CheckConstraint(
                condition=models.Q(default_ideal_cycle_time_seconds__isnull=True)
                | models.Q(default_ideal_cycle_time_seconds__gt=0),
                name="line_default_ideal_cycle_time_positive",
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="cycle_time_mode",
            field=models.CharField(choices=MODE_CHOICES, default="INHERIT", max_length=10),
        ),
        migrations.AddField(
            model_name="station",
            name="schedule_mode",
            field=models.CharField(choices=MODE_CHOICES, default="INHERIT", max_length=10),
        ),
        migrations.AlterField(
            model_name="stationstatusnotification",
            name="next_due_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="ProductionShift",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100)),
                ("start_time", models.TimeField()),
                ("end_time", models.TimeField()),
                ("working_days", models.PositiveSmallIntegerField()),
                ("is_enabled", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("production_line", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                    related_name="shifts", to="core.productionline",
                )),
                ("station", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                    related_name="shifts", to="core.station",
                )),
            ],
            options={
                "ordering": ["start_time", "id"],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(production_line__isnull=False, station__isnull=True)
                        | models.Q(production_line__isnull=True, station__isnull=False),
                        name="shift_has_exactly_one_owner",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(working_days__gte=1, working_days__lte=127),
                        name="shift_working_days_valid",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ShiftBreak",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100)),
                ("start_time", models.TimeField()),
                ("end_time", models.TimeField()),
                ("is_enabled", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("shift", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="breaks", to="core.productionshift",
                )),
            ],
            options={
                "ordering": ["start_time", "id"],
                "constraints": [
                    models.CheckConstraint(
                        condition=~models.Q(start_time=models.F("end_time")), name="break_not_empty",
                    ),
                ],
            },
        ),
    ]
