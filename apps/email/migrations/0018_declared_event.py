from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('email', '0017_message_trace_context'),
    ]

    operations = [
        migrations.CreateModel(
            name='DeclaredEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.CharField(max_length=128, unique=True)),
                ('service', models.CharField(db_index=True, max_length=64)),
                ('definition', models.JSONField()),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'ordering': ['key'],
            },
        ),
    ]
